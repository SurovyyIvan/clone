import json
import pytest
import base64
import io
from unittest.mock import patch, MagicMock, Mock
from vision import vision
from llm.providers.openai_client import VisionError

SAMPLE_IMAGE_URL = "https://drive.google.com/file/d/link/view?usp=drive_link"
URL_WITHOUT_SIGNATURE = "https://drive.google.com/file/d/link/view?usp=sharing"
URL_WITH_SIGNATURE = "https://drive.google.com/file/d/link/view?usp=drive_link"

# OCR результат, соответствующий этому паспорту
MOCK_OCR_RESULT = {
    "fields": {
        "first_name": "0000000",
        "last_name": "0000000",
        "passport_number": "HB3333333",
        "identification_number": "0000000H000PB0",
        "date_of_birth": "1944-00-09",
        "expiry_date": "00.00.2028",
        "nationality": "REPUBLIC OF BELARUS",
    },
    "confidence": 0.93
}


@pytest.fixture
def db_fields():
    return {
        "first_name": "0000000",
        "last_name": "0000000",
        "passport_number": "HB3333333",
        "identification_number": "0000000H000PB0",
        "date_of_birth": "1944-00-09",
        "expiry_date": "00.00.2028",
        "nationality": "REPUBLIC OF BELARUS",
    }


@patch("vision.Vision._ocr_passport", return_value=MOCK_OCR_RESULT)
@patch("vision.Vision._compare_passport_fields")
def test_passport_verification_verified(mock_compare, mock_ocr, db_fields):
    """Паспорт совпадает с базой, OCR уверен."""
    mock_compare.return_value = {"match_ratio": 1.0, "diffs": []}

    result = vision.passport_verification(SAMPLE_IMAGE_URL, db_fields)

    assert result["status"] == "verified"
    assert result["confidence"] == pytest.approx(0.93)
    assert result["match_ratio"] == 1.0
    assert result["diffs"] == []


@patch("vision.Vision._ocr_passport", return_value={**MOCK_OCR_RESULT, "confidence": 0.6})
def test_passport_verification_retry(mock_ocr, db_fields):
    """OCR низкой уверенности — требуется повторная загрузка фото."""
    result = vision.passport_verification(SAMPLE_IMAGE_URL, db_fields)
    assert result["status"] == "retry"
    assert result["diffs"] is None
    assert result["match_ratio"] is None


@patch("vision.Vision._ocr_passport", side_effect=VisionError("OCR failed"))
def test_passport_verification_vision_error(mock_ocr, db_fields):
    """Ошибка OCR должна вернуть статус error."""
    result = vision.passport_verification(SAMPLE_IMAGE_URL, db_fields)
    assert result["status"] == "error"
    assert result["confidence"] == 0.0


@patch("vision.Vision._ocr_passport", return_value=MOCK_OCR_RESULT)
@patch("vision.Vision._compare_passport_fields")
def test_passport_verification_mismatch(mock_compare, mock_ocr, db_fields):
    """Паспорт распознан, но есть расхождения с базой."""
    mock_compare.return_value = {
        "match_ratio": 0.95,
        "diffs": [{"field": "date_of_birth", "similarity": 0.7}],
    }

    result = vision.passport_verification(SAMPLE_IMAGE_URL, db_fields)
    assert result["status"] == "mismatch"
    assert result["diffs"]
    assert result["diffs"][0]["field"] == "date_of_birth"


# ============================================================================
# Tests for _normalize_value
# ============================================================================

class TestNormalizeValue:
    """Test suite for _normalize_value method"""
    
    def test_normalize_empty_string(self):
        """Empty string should return empty string"""
        assert vision._normalize_value("") == ""
        assert vision._normalize_value(None) == ""
    
    def test_normalize_removes_spaces_and_uppercase(self):
        """Should remove spaces and convert to uppercase"""
        assert vision._normalize_value("John Doe") == "JOHNDOE"
        assert vision._normalize_value("  test  ") == "TEST"
    
    def test_normalize_date_yyyy_mm_dd(self):
        """Date in YYYY-MM-DD format should be normalized"""
        assert vision._normalize_value("2000-01-15") == "2000-01-15"
        assert vision._normalize_value("1990-12-31") == "1990-12-31"
    
    def test_normalize_date_dd_mm_yyyy_with_dots(self):
        """Date in DD.MM.YYYY format should convert to YYYY-MM-DD"""
        assert vision._normalize_value("15.01.2000") == "2000-01-15"
        assert vision._normalize_value("31.12.1990") == "1990-12-31"
    
    def test_normalize_date_dd_mm_yyyy_with_slashes(self):
        """Date in DD/MM/YYYY format should convert to YYYY-MM-DD"""
        assert vision._normalize_value("15/01/2000") == "2000-01-15"
        assert vision._normalize_value("31/12/1990") == "1990-12-31"
    
    def test_normalize_date_dd_mm_yyyy_with_dashes(self):
        """Date in DD-MM-YYYY format should convert to YYYY-MM-DD"""
        assert vision._normalize_value("15-01-2000") == "2000-01-15"
        assert vision._normalize_value("31-12-1990") == "1990-12-31"
    
    def test_normalize_non_date_string(self):
        """Non-date strings should be uppercased and spaces removed"""
        assert vision._normalize_value("AB1234567") == "AB1234567"
        assert vision._normalize_value("passport number") == "PASSPORTNUMBER"


# ============================================================================
# Tests for _encode_image_bytes
# ============================================================================

class TestEncodeImageBytes:
    """Test suite for _encode_image_bytes method"""
    
    def test_encode_simple_bytes(self):
        """Should encode bytes to base64 string"""
        test_bytes = b"Hello, World!"
        expected = base64.b64encode(test_bytes).decode("utf-8")
        assert vision._encode_image_bytes(test_bytes) == expected
    
    def test_encode_empty_bytes(self):
        """Should handle empty bytes"""
        assert vision._encode_image_bytes(b"") == ""
    
    def test_encode_returns_string(self):
        """Should return string, not bytes"""
        result = vision._encode_image_bytes(b"test")
        assert isinstance(result, str)


# ============================================================================
# Tests for _download_from_gdrive
# ============================================================================

class TestDownloadFromGDrive:
    """Test suite for _download_from_gdrive method"""
    
    @patch("vision.build")
    def test_download_success(self, mock_build):
        """Should successfully download file from Google Drive"""
        mock_service = MagicMock()
        mock_build.return_value = mock_service
        
        mock_request = MagicMock()
        mock_service.files().get_media.return_value = mock_request
        
        # Mock downloader
        test_content = b"PDF content here"
        mock_downloader = MagicMock()
        mock_downloader.next_chunk.side_effect = [
            (MagicMock(), False),
            (MagicMock(), True)
        ]
        
        with patch("vision.MediaIoBaseDownload") as mock_download_class:
            mock_download_class.return_value = mock_downloader
            with patch("vision.io.BytesIO") as mock_bytesio:
                mock_fh = MagicMock()
                mock_fh.getvalue.return_value = test_content
                mock_bytesio.return_value = mock_fh
                
                result = vision._download_from_gdrive(SAMPLE_IMAGE_URL)
                assert result == test_content
    
    @patch("vision.build")
    def test_download_invalid_url(self, mock_build):
        """Should raise VisionError for invalid URL"""
        with pytest.raises(VisionError, match="Failed to download"):
            vision._download_from_gdrive("invalid_url")
    
    @patch("vision.build", side_effect=Exception("Drive API error"))
    def test_download_api_error(self, mock_build):
        """Should raise VisionError on API error"""
        with pytest.raises(VisionError, match="Failed to download"):
            vision._download_from_gdrive(SAMPLE_IMAGE_URL)


# ============================================================================
# Tests for _pdf_to_images
# ============================================================================

class TestPdfToImages:
    """Test suite for _pdf_to_images method"""
    
    @patch("vision.pdfium.PdfDocument")
    def test_pdf_to_images_success(self, mock_pdf_class):
        """Should convert PDF to list of JPEG bytes"""
        # Mock PDF document
        mock_pdf = MagicMock()
        mock_pdf.__len__.return_value = 2  # 2 pages
        
        # Mock pages
        mock_page1 = MagicMock()
        mock_page2 = MagicMock()
        mock_pdf.__iter__.return_value = [mock_page1, mock_page2]
        
        # Mock bitmaps
        mock_bitmap1 = MagicMock()
        mock_bitmap2 = MagicMock()
        mock_page1.render.return_value = mock_bitmap1
        mock_page2.render.return_value = mock_bitmap2
        
        # Mock PIL images
        mock_pil1 = MagicMock()
        mock_pil2 = MagicMock()
        mock_bitmap1.to_pil.return_value = mock_pil1
        mock_bitmap2.to_pil.return_value = mock_pil2
        
        mock_pdf_class.return_value = mock_pdf
        
        # Mock PIL save
        def mock_save(output, **kwargs):
            output.write(b"fake_jpeg_data")
        
        mock_pil1.save = mock_save
        mock_pil2.save = mock_save
        
        result = vision._pdf_to_images(b"fake_pdf_bytes")
        
        assert len(result) == 2
        assert all(isinstance(img, bytes) for img in result)
        mock_page1.render.assert_called_once_with(scale=2.0)
        mock_page2.render.assert_called_once_with(scale=2.0)
    
    @patch("vision.pdfium.PdfDocument")
    def test_pdf_to_images_empty_pdf(self, mock_pdf_class):
        """Should raise VisionError for PDF with no pages"""
        mock_pdf = MagicMock()
        mock_pdf.__len__.return_value = 0
        mock_pdf_class.return_value = mock_pdf
        
        with pytest.raises(VisionError, match="PDF has no pages"):
            vision._pdf_to_images(b"fake_pdf_bytes")
    
    @patch("vision.pdfium.PdfDocument", side_effect=Exception("Invalid PDF"))
    def test_pdf_to_images_invalid_pdf(self, mock_pdf_class):
        """Should raise VisionError for invalid PDF"""
        with pytest.raises(VisionError, match="Failed to convert PDF"):
            vision._pdf_to_images(b"invalid_pdf_bytes")


# ============================================================================
# Tests for _compare_passport_fields
# ============================================================================

class TestComparePassportFields:
    """Test suite for _compare_passport_fields method"""
    
    def test_compare_identical_fields(self):
        """Should return perfect match for identical fields"""
        ocr_fields = {
            "first_name": "JOHN",
            "last_name": "DOE",
            "passport_number": "AB1234567"
        }
        db_fields = ocr_fields.copy()
        
        result = vision._compare_passport_fields(ocr_fields, db_fields)
        
        assert result["match_ratio"] == 1.0
        assert result["diffs"] == []
    
    def test_compare_different_fields(self):
        """Should detect differences between fields"""
        ocr_fields = {
            "first_name": "JOHN",
            "last_name": "DOE",
            "passport_number": "AB1234567"
        }
        db_fields = {
            "first_name": "JANE",
            "last_name": "DOE",
            "passport_number": "AB1234567"
        }
        
        result = vision._compare_passport_fields(ocr_fields, db_fields, tau=0.98)
        
        assert result["match_ratio"] < 1.0
        assert len(result["diffs"]) == 1
        assert result["diffs"][0]["field"] == "first_name"
        assert result["diffs"][0]["expected"] == "JANE"
        assert result["diffs"][0]["ocr_value"] == "JOHN"
    
    def test_compare_with_date_normalization(self):
        """Should normalize dates before comparison"""
        ocr_fields = {
            "date_of_birth": "15.01.2000"
        }
        db_fields = {
            "date_of_birth": "2000-01-15"
        }
        
        result = vision._compare_passport_fields(ocr_fields, db_fields)
        
        assert result["match_ratio"] == 1.0
        assert result["diffs"] == []
    
    def test_compare_empty_fields_raises_error(self):
        """Should raise ValueError for empty fields"""
        with pytest.raises(ValueError, match="cannot be empty"):
            vision._compare_passport_fields({}, {"field": "value"})
        
        with pytest.raises(ValueError, match="cannot be empty"):
            vision._compare_passport_fields({"field": "value"}, {})
    
    def test_compare_missing_ocr_field(self):
        """Should handle missing OCR fields as empty strings"""
        ocr_fields = {
            "first_name": "JOHN"
        }
        db_fields = {
            "first_name": "JOHN",
            "last_name": "DOE"
        }
        
        result = vision._compare_passport_fields(ocr_fields, db_fields, tau=0.98)
        
        assert len(result["diffs"]) == 1
        assert result["diffs"][0]["field"] == "last_name"
        assert result["diffs"][0]["ocr_value"] == ""


# ============================================================================
# Tests for _ocr_passport
# ============================================================================

class TestOcrPassport:
    """Test suite for _ocr_passport method"""
    
    @patch("vision.Vision._download_from_gdrive")
    @patch("llm.providers.openai_client.llm.analyze_image")
    def test_ocr_passport_success(self, mock_analyze_image, mock_download):
        """Should successfully extract passport data"""
        mock_download.return_value = b"fake_image_data"
        
        mock_response = json.dumps({
            "fields": {
                "first_name": "JOHN",
                "last_name": "DOE",
                "passport_number": "AB1234567",
                "identification_number": "1234567A123PB1",
                "date_of_birth": "1990-01-15",
                "expiry_date": "2030-01-15",
                "nationality": "BELARUS"
            },
            "confidence": 0.95
        })
        mock_analyze_image.return_value = mock_response
        
        result = vision._ocr_passport(SAMPLE_IMAGE_URL)
        
        assert "fields" in result
        assert "confidence" in result
        assert result["confidence"] == 0.95
        assert result["fields"]["first_name"] == "JOHN"
    
    @patch("vision.Vision._download_from_gdrive")
    @patch("llm.providers.openai_client.llm.analyze_image")
    def test_ocr_passport_with_json_markdown(self, mock_analyze_image, mock_download):
        """Should handle JSON wrapped in markdown code blocks"""
        mock_download.return_value = b"fake_image_data"
        
        mock_response = "```json\n" + json.dumps({
            "fields": {"first_name": "JOHN"},
            "confidence": 0.9
        }) + "\n```"
        mock_analyze_image.return_value = mock_response
        
        result = vision._ocr_passport(SAMPLE_IMAGE_URL)
        
        assert result["fields"]["first_name"] == "JOHN"
        assert result["confidence"] == 0.9
    
    @patch("vision.Vision._download_from_gdrive")
    @patch("llm.providers.openai_client.llm.analyze_image")
    def test_ocr_passport_invalid_json(self, mock_analyze_image, mock_download):
        """Should raise VisionError for invalid JSON"""
        mock_download.return_value = b"fake_image_data"
        mock_analyze_image.return_value = "not valid json"
        
        with pytest.raises(VisionError, match="Invalid JSON response"):
            vision._ocr_passport(SAMPLE_IMAGE_URL)
    
    @patch("vision.Vision._download_from_gdrive")
    @patch("llm.providers.openai_client.llm.analyze_image")
    def test_ocr_passport_missing_fields(self, mock_analyze_image, mock_download):
        """Should raise VisionError for missing required fields"""
        mock_download.return_value = b"fake_image_data"
        mock_response = json.dumps({"fields": {}, "no_confidence": 0.9})
        mock_analyze_image.return_value = mock_response
        
        with pytest.raises(VisionError, match="Invalid response structure"):
            vision._ocr_passport(SAMPLE_IMAGE_URL)


# ============================================================================
# Tests for has_signature
# ============================================================================

class TestHasSignature:
    """Test suite for has_signature method"""
    
    @patch("vision.Vision._download_from_gdrive")
    @patch("vision.Vision._pdf_to_images")
    @patch("llm.providers.openai_client.llm.analyze_image")
    def test_has_signature_present(self, mock_analyze_image, mock_pdf_to_images, mock_download):
        """Should detect signature present above threshold"""
        mock_download.return_value = b"fake_pdf_data"
        mock_pdf_to_images.return_value = [b"page1", b"page2", b"page3"]
        
        mock_response = json.dumps({
            "present": True,
            "score": 0.95
        })
        mock_analyze_image.return_value = mock_response
        
        result = vision.has_signature(URL_WITHOUT_SIGNATURE, score_threshold=0.7)
        
        assert result["present"] is True
        assert result["score"] == 0.95
    
    @patch("vision.Vision._download_from_gdrive")
    @patch("vision.Vision._pdf_to_images")
    @patch("llm.providers.openai_client.llm.analyze_image")
    def test_has_signature_absent(self, mock_analyze_image, mock_pdf_to_images, mock_download):
        """Should detect no signature"""
        mock_download.return_value = b"fake_pdf_data"
        mock_pdf_to_images.return_value = [b"page1"]
        
        mock_response = json.dumps({
            "present": False,
            "score": 0.3
        })
        mock_analyze_image.return_value = mock_response
        
        result = vision.has_signature(URL_WITHOUT_SIGNATURE, score_threshold=0.7)
        
        assert result["present"] is False
        assert result["score"] == 0.3
    
    @patch("vision.Vision._download_from_gdrive")
    @patch("vision.Vision._pdf_to_images")
    @patch("llm.providers.openai_client.llm.analyze_image")
    def test_has_signature_below_threshold(self, mock_analyze_image, mock_pdf_to_images, mock_download):
        """Should return False when score is below threshold"""
        mock_download.return_value = b"fake_pdf_data"
        mock_pdf_to_images.return_value = [b"page1"]
        
        mock_response = json.dumps({
            "present": True,
            "score": 0.65
        })
        mock_analyze_image.return_value = mock_response
        
        result = vision.has_signature(URL_WITHOUT_SIGNATURE, score_threshold=0.7)
        
        assert result["present"] is False  # Below threshold
        assert result["score"] == 0.65
    
    @patch("vision.Vision._download_from_gdrive")
    @patch("vision.Vision._pdf_to_images")
    @patch("llm.providers.openai_client.llm.analyze_image")
    def test_has_signature_service_agreement(self, mock_analyze_image, mock_pdf_to_images, mock_download):
        """Should use second-to-last page for service agreements"""
        mock_download.return_value = b"fake_pdf_data"
        mock_pdf_to_images.return_value = [b"page1", b"page2", b"page3"]
        
        mock_response = json.dumps({
            "present": True,
            "score": 0.85
        })
        mock_analyze_image.return_value = mock_response
        
        result = vision.has_signature(URL_WITHOUT_SIGNATURE, score_threshold=0.7, is_service_agreement=True)
        
        assert result["present"] is True
        # Should have used page2 (index -2) instead of page3 (index -1)
        mock_analyze_image.assert_called_once()
    
    @patch("vision.Vision._download_from_gdrive")
    @patch("vision.Vision._pdf_to_images")
    @patch("llm.providers.openai_client.llm.analyze_image")
    def test_has_signature_invalid_json(self, mock_analyze_image, mock_pdf_to_images, mock_download):
        """Should raise VisionError for invalid JSON response"""
        mock_download.return_value = b"fake_pdf_data"
        mock_pdf_to_images.return_value = [b"page1"]
        mock_analyze_image.return_value = "invalid json"
        
        with pytest.raises(VisionError, match="Invalid JSON response"):
            vision.has_signature(URL_WITHOUT_SIGNATURE)
    
    @patch("vision.Vision._download_from_gdrive", side_effect=VisionError("Download failed"))
    def test_has_signature_download_error(self, mock_download):
        """Should raise VisionError on download failure"""
        with pytest.raises(VisionError, match="Download failed"):
            vision.has_signature(URL_WITHOUT_SIGNATURE)
