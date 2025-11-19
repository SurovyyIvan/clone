import unittest
from agents.utils.message_history import escape_markdown_v2, _push_history 

class TestMessageHistory(unittest.TestCase):

    def test_escape_markdown_v2(self):
        self.assertEqual(escape_markdown_v2("Hello *world*!"), "Hello \\*world\\*!")
        self.assertEqual(escape_markdown_v2("Link: [Google](https://google.com)"), "Link: \\[Google\\]\\(https://google.com\\)")
        self.assertEqual(escape_markdown_v2("Code `print(\"hello\")`"), "Code \\`print(\"hello\")\\`")
        self.assertEqual(escape_markdown_v2("Line with _underscore_ and *asterisk*"), "Line with \\_underscore\\_ and \\*asterisk\\*")
        self.assertEqual(escape_markdown_v2("Text with #hash and +plus"), "Text with \\#hash and \\+plus")
        self.assertEqual(escape_markdown_v2("No special chars"), "No special chars")
        self.assertEqual(escape_markdown_v2("Text with |pipe| and {brace}"), "Text with \\|pipe\\| and \\{brace\\}")
        self.assertEqual(escape_markdown_v2("Text with .dot and !exclamation"), "Text with \\.dot and \\!exclamation")

    def test_push_history_trimming(self):
        state = {"message_history": []}
        state = _push_history(state, "user", "message 1")
        state = _push_history(state, "assistant", "message 2")
        state = _push_history(state, "user", "message 3")
        state = _push_history(state, "assistant", "message 4")
        
        self.assertEqual(len(state["message_history"]), 4)
        self.assertEqual(state["message_history"][0]['message'], "message 1")
        self.assertEqual(state["message_history"][3]['message'], "message 4")

        state = _push_history(state, "user", "message 5")
        self.assertEqual(len(state["message_history"]), 4)
        self.assertEqual(state["message_history"][0]['message'], "message 2")
        self.assertEqual(state["message_history"][3]['message'], "message 5")

    def test_push_history_escaping(self):
        state = {"message_history": []}
        state = _push_history(state, "user", "Hello *world*!")
        self.assertEqual(state["message_history"][0]['message'], "Hello \\*world\\*!")

        state = _push_history(state, "assistant", "Link: [Google](https://google.com)")
        self.assertEqual(state["message_history"][1]['message'], "Link: \\[Google\\]\\(https://google.com\\)")

if __name__ == '__main__':
    unittest.main()
