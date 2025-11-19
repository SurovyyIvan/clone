import json
from typing import Dict, Any, List
from difflib import SequenceMatcher
from llm.providers.openai_client import llm, VisionError    
import logging
from datetime import datetime
import pypdfium2 as pdfium
import io
import base64
from dependencies import get_drive

logger = logging.getLogger(__name__)

drive = get_drive()
drive.authenticate_drive()

def _encode_image_bytes(image_bytes: bytes) -> str:
    return base64.b64encode(image_bytes).decode("utf-8")


def _normalize_value(value: str) -> str:
    if not value:
        return ""

    val = str(value).strip().upper().replace(" ", "")

    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(val, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass

    return val


def _ocr_passport(gdrive_url: str) -> Dict[str, Any]:
    prompt = """
        You are an OCR system. Transcribe passport EXACTLY as printed. 
        Do NOT correct, normalize or infer missing characters.
        Extract all passport data from this image and return it as a valid JSON object.

        Required fields:
        - first_name: given name in Latin alphabet as shown on passport
        - last_name: Capitalized surname in Latin alphabet as shown on passport
        - passport_number: Passport or card number. Must match pattern r"^(AB|BM|HB|KH|MP|MC|KB|PP|SP|DP)\\d{7}$"
        - identification_number: National ID. Must match pattern r"^\\d{7}[ABCHKEM]\\d{3}(PB|BI|BA)\\d$"
        - date_of_birth: Birth date in YYYY-MM-DD format
        - expiry_date: Passport expiry date in YYYY-MM-DD format
        - nationality: Country of citizenship in Latin alphabet as shown on passport

        Also include:
        - confidence: Overall confidence in extraction accuracy between 0 and 1

        If a field is not visible or unclear, set its value to empty string "" and return low confidence.

        Return ONLY valid JSON in this exact format:
        {
        "fields": ..., 
        "confidence": float between 0 and 1
        }
        """
    
    try:
        # Get response from vision API
        file_id = gdrive_url.split("/d/")[1].split("/")[0]
        image_bytes = drive.download_file_from_drive(file_id)
        base64_image = _encode_image_bytes(image_bytes)
        raw_response = llm.analyze_image(base64_image, prompt)
        
        # Parse JSON response
        response_text = raw_response.strip()
        if response_text.startswith("```json"):
            response_text = response_text[7:]
        if response_text.startswith("```"):
            response_text = response_text[3:]
        if response_text.endswith("```"):
            response_text = response_text[:-3]
        response_text = response_text.strip()
        
        parsed = json.loads(response_text)
        
        # Validate structure
        if "fields" not in parsed or "confidence" not in parsed:
            raise VisionError("Invalid response structure from vision API")
        
        logger.info(f"OCR successful. Confidence: {parsed['confidence']:.2f}")
        return parsed
        
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse JSON response: {e}")
        raise VisionError(f"Invalid JSON response from vision API: {e}") from e
        
    except Exception as e:
        logger.error(f"OCR failed: {e}")
        raise VisionError(f"OCR processing failed: {e}") from e


def _compare_passport_fields(ocr_fields: Dict[str, str], db_fields: Dict[str, str], tau: float = 0.98) -> Dict[str, Any]:
    if not db_fields or not ocr_fields:
        raise ValueError("db_fields and ocr_fields cannot be empty")

    diffs: List[Dict[str, Any]] = []
    total_score = 0.0
    num_fields = len(db_fields)

    for field, expected_val in db_fields.items():
        ocr_val = ocr_fields.get(field, "")
        norm_expected = _normalize_value(expected_val)
        norm_ocr = _normalize_value(ocr_val)

        score = SequenceMatcher(None, norm_expected, norm_ocr).ratio()
        if score < tau:
            diffs.append({
                "field": field,
                "expected": expected_val,
                "ocr_value": ocr_val,
                "similarity": round(score, 3)
            })

        total_score += score

    match_ratio = round(total_score / num_fields, 3) if num_fields > 0 else 0.0

    result = {
        "match_ratio": match_ratio,
        "diffs": diffs
    }

    logger.info(f"Passport comparison done. Match ratio: {match_ratio}, Diffs: {len(diffs)}")
    return result


def passport_verification(gdrive_url: str, db_fields: Dict[str, str], confidence_threshold: float = 0.85, similarity_threshold: float = 0.98) -> Dict[str, Any]:
    """
    End-to-end passport verification pipeline:
    1. Runs OCR on the passport image.
    2. If OCR confidence is below `confidence_threshold`, request photo reupload.
    3. Otherwise, compares OCR fields with database fields.
    
    Returns:
    {
        "status": "retry" | "verified" | "mismatch",
        "confidence": float,
        "match_ratio": Optional[float],
        "diffs": Optional[List[Dict[str, Any]]],
    }
    """
    try:
        ocr_result = _ocr_passport(gdrive_url)
        confidence = ocr_result.get("confidence", 0.0)

        if confidence < confidence_threshold:
            logger.warning(
                f"OCR confidence too low ({confidence:.2f}). Requesting photo reupload."
            )
            return {
                "status": "retry",
                "confidence": confidence,
                "match_ratio": None,
                "diffs": None,
            }

        comparison = _compare_passport_fields(ocr_result["fields"], db_fields, tau=similarity_threshold)
        match_ratio = comparison["match_ratio"]
        diffs = comparison["diffs"]

        status = "mismatch" if diffs else "verified"

        result = {
            "status": status,
            "confidence": confidence,
            "match_ratio": match_ratio,
            "diffs": diffs,
        }

        logger.info(
            f"Verification complete. Status: {status}, Confidence: {confidence:.2f}, Match: {match_ratio:.3f}"
        )
        return result

    except VisionError as e:
        logger.error(f"Vision error: {e}")
        return {
            "status": "error",
            "confidence": 0.0,
            "match_ratio": None,
            "diffs": None,
        }
    except Exception as e:
        logger.exception("Unexpected error during passport verification")
        return {
            "status": "error",
            "confidence": 0.0,
            "match_ratio": None,
            "diffs": None,
        }


def _pdf_to_images(pdf_bytes: bytes) -> list[bytes]:
    """Convert PDF bytes to list of JPEG image bytes using pypdfium2"""
    try:
        pdf = pdfium.PdfDocument(pdf_bytes)
        
        if len(pdf) == 0:
            raise VisionError("PDF has no pages")
        
        result = []
        for page in pdf:
            # Render page to bitmap
            bitmap = page.render(scale=2.0)  # 2x scale for better quality
            pil_image = bitmap.to_pil()
            
            # Convert PIL image to JPEG bytes
            with io.BytesIO() as output:
                pil_image.save(output, format="JPEG", quality=95)
                result.append(output.getvalue())
            
            # Cleanup
            bitmap.close()
            page.close()
        
        pdf.close()
        return result
        
    except Exception as e:
        logger.error(f"PDF to image conversion failed: {e}")
        raise VisionError(f"Failed to convert PDF to images: {e}") from e


def has_signature(pdf_url: str, score_threshold: float = 0.7, is_service_agreement: bool = False) -> Dict[str, Any]:
    """
    Detects whether a handwritten signature by service provider is present on a PDF page.
    
    Args:
        pdf_url: URL to the PDF/image to analyze
        score_threshold: Minimum confidence score to consider signature present (0-1)
    
    Returns:
        {
            "present": bool,
            "score": float,
        }
    """
    prompt = """
        Analyze this document and determine if there is a handwritten signature by a service provider present.
        
        Look for:
        - Handwritten signatures (cursive or script writing)
        - Signature fields that are filled in
        - Provider/official signatures (not just printed names)
        
        Return ONLY valid JSON in this exact format:
        {
            "present": true or false,
            "score": float between 0 and 1 indicating confidence,
        }
        
        If no signature is detected, set present to false, score to confidence of absence.
        """
    
    try:
        # Get response from vision API  
        file_id = pdf_url.split("/d/")[1].split("/")[0]
        pdf_bytes = drive.download_file_from_drive(file_id)
        images = _pdf_to_images(pdf_bytes)

        image = images[-2] if is_service_agreement else images[-1]
        base64_image = _encode_image_bytes(image)
        raw_response = llm.analyze_image(base64_image, prompt)

        # Parse JSON response
        response_text = raw_response.strip()
        if response_text.startswith("```json"):
            response_text = response_text[7:]
        if response_text.startswith("```"):
            response_text = response_text[3:]
        if response_text.endswith("```"):
            response_text = response_text[:-3]
        response_text = response_text.strip()
        
        parsed = json.loads(response_text)
        
        # Validate structure
        if "present" not in parsed or "score" not in parsed:
            raise VisionError("Invalid response structure from vision API")
        
        score = parsed.get("score", 0.0)
        
        # Apply threshold
        present = parsed.get("present", False) and score >= score_threshold
        
        result = {
            "present": present,
            "score": score,
        }
        
        logger.info(f"Signature detection complete. Present: {present}, Score: {score:.2f}")
        return result
        
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse JSON response: {e}")
        raise VisionError(f"Invalid JSON response from vision API: {e}") from e
        
    except Exception as e:
        logger.error(f"Signature detection failed: {e}")
        raise VisionError(f"Signature detection failed: {e}") from e