"""附件准入规则：帖子附件与私有协作附件共用同一套校验，纯逻辑、不连库。"""

import base64
import io
import unittest
import zipfile

from rag_tech_retriever.platform.community_uploads import (
    MAX_BYTES,
    UploadRejected,
    validate_upload,
)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def docx_bytes(with_macro: bool = False) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", "<Types/>")
        package.writestr("word/document.xml", "<w:document/>")
        if with_macro:
            package.writestr("word/vbaProject.bin", b"macro")
    return buffer.getvalue()


class Accepted(unittest.TestCase):
    def test_text_and_pdf_and_png_and_jpeg(self):
        cases = [
            ("note.txt", b"hello\nworld", "text/plain"),
            ("doc.pdf", b"%PDF-1.7\nbody\n%%EOF", "application/pdf"),
            ("pic.png", b"\x89PNG\r\n\x1a\n" + bytes(4) + b"IHDR" + bytes(8), "image/png"),
            ("photo.JPG", b"\xff\xd8\xff\xe0" + bytes(4) + b"\xff\xd9", "image/jpeg"),
        ]
        for name, blob, mime in cases:
            got_name, got_mime, got_blob = validate_upload(name, b64(blob))
            self.assertEqual(got_name, name)
            self.assertEqual(got_mime, mime, name)
            self.assertEqual(got_blob, blob)

    def test_office_documents(self):
        name, mime, blob = validate_upload("report.docx", b64(docx_bytes()))
        self.assertEqual(name, "report.docx")
        self.assertTrue(mime.endswith("wordprocessingml.document"))
        self.assertEqual(blob, docx_bytes())

    def test_name_is_trimmed(self):
        self.assertEqual(validate_upload("  a.txt  ", b64(b"x"))[0], "a.txt")


class Rejected(unittest.TestCase):
    def assertRejected(self, name, payload, status):
        with self.assertRaises(UploadRejected) as ctx:
            validate_upload(name, payload)
        self.assertEqual(ctx.exception.status, status)
        self.assertTrue(ctx.exception.message)

    def test_filename_rules(self):
        for name in ("", "   ", "a/b.txt", "a\\b.txt", "bad\x00name.txt", "x" * 200 + ".txt"):
            self.assertRejected(name, b64(b"x"), 422)

    def test_extension_whitelist(self):
        for name in ("a.exe", "a.svg", "a.zip", "a", "a.pdf.exe"):
            self.assertRejected(name, b64(b"x"), 415)

    def test_base64_and_size(self):
        self.assertRejected("a.txt", "not base64 !!", 422)
        self.assertRejected("a.txt", b64(b""), 413)
        self.assertRejected("a.txt", b64(b"x" * (MAX_BYTES + 1)), 413)

    def test_structure_must_match_extension(self):
        # 扩展名与魔数不一致一律拒绝，避免把可执行文件改名后混入
        self.assertRejected("fake.pdf", b64(b"MZ\x90\x00 not a pdf"), 415)
        self.assertRejected("fake.png", b64(b"GIF89a"), 415)
        self.assertRejected("fake.jpg", b64(b"\xff\xd8\xff not closed"), 415)
        self.assertRejected("fake.txt", b64(b"bin\x00ary"), 415)

    def test_office_macro_and_missing_main_part_are_refused(self):
        self.assertRejected("macro.docx", b64(docx_bytes(with_macro=True)), 415)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as package:
            package.writestr("[Content_Types].xml", "<Types/>")
        self.assertRejected("empty.docx", b64(buffer.getvalue()), 415)
        self.assertRejected("sheet.xlsx", b64(docx_bytes()), 415)


if __name__ == "__main__":
    unittest.main()
