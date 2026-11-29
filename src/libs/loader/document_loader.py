"""Text, Markdown and DOCX loading alongside the existing PDF parser."""

import hashlib
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from src.core.types import Document
from src.libs.loader.base_loader import BaseLoader
from src.libs.loader.pdf_loader import PdfLoader


class DocumentLoader(BaseLoader):
    SUPPORTED = {".pdf", ".txt", ".md", ".docx"}

    def __init__(self, **kwargs):
        self.pdf_options = kwargs

    def load(self, file_path: str | Path) -> Document:
        path = self._validate_file(file_path)
        suffix = path.suffix.lower()
        if suffix not in self.SUPPORTED:
            raise ValueError("仅支持 PDF、TXT、Markdown 和 DOCX 文件。")
        if suffix == ".pdf":
            return PdfLoader(**self.pdf_options).load(path)
        raw = path.read_bytes()
        if suffix == ".docx":
            with ZipFile(path) as archive:
                entries = archive.infolist()
                if len(entries) > 3000 or sum(item.file_size for item in entries) > 100 * 1024 * 1024:
                    raise ValueError("DOCX 解压后的内容过大。")
                info = archive.getinfo("word/document.xml")
                if info.file_size > 30 * 1024 * 1024:
                    raise ValueError("DOCX 正文过大。")
                xml = ElementTree.fromstring(archive.read(info))
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            text = "\n".join("".join(t.text or "" for t in p.findall(".//w:t", ns))
                             for p in xml.findall(".//w:p", ns))
        else:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("gb18030")
            if "\x00" in text:
                raise ValueError("文件不是可读取的纯文本。")
        if not text.strip():
            raise ValueError("文件中没有可导入的正文。")
        digest = hashlib.sha256(raw).hexdigest()
        return Document(id=f"doc_{digest[:16]}", text=text, metadata={
            "source_path": str(path), "doc_type": suffix[1:], "doc_hash": digest,
            "title": next((line.lstrip("# ").strip() for line in text.splitlines() if line.strip()), path.stem)[:120],
        })
