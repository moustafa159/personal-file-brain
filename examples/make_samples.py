"""Generate clearly-labelled SYNTHETIC sample files for demo/evaluation.
No real personal data. Run: python examples/make_samples.py [target_dir]
"""
import json
import os
import shutil
import sys
import zipfile

BASE = os.path.dirname(os.path.abspath(__file__))


def make_pdf(path, pages):
    """Minimal multi-page PDF with extractable English text."""
    objects = []
    def obj(body):
        objects.append(body if isinstance(body, bytes) else body.encode())
        return len(objects)
    font = obj("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids = []
    for lines in pages:
        stream = "BT /F1 14 Tf 50 780 Td "
        for i, line in enumerate(lines):
            esc = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream += f"({esc}) Tj " + ("0 -24 Td " if i < len(lines) - 1 else "")
        stream += "ET"
        content = obj(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        page_ids.append((content, lines))
    pages_id_placeholder = len(objects) + len(page_ids) + 1
    real_page_ids = []
    for content, _ in page_ids:
        real_page_ids.append(obj(
            f"<< /Type /Page /Parent {pages_id_placeholder} 0 R /MediaBox [0 0 612 842]"
            f" /Contents {content} 0 R /Resources << /Font << /F1 {font} 0 R >> >> >>"))
    kids = " ".join(f"{i} 0 R" for i in real_page_ids)
    pages_id = obj(f"<< /Type /Pages /Kids [{kids}] /Count {len(real_page_ids)} >>")
    assert pages_id == pages_id_placeholder, (pages_id, pages_id_placeholder)
    catalog = obj(f"<< /Type /Catalog /Pages {pages_id} 0 R >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R >>\n"
            f"startxref\n{xref}\n%%EOF").encode()
    with open(path, "wb") as f:
        f.write(out)


def make_image(path, lines, accent=(180, 0, 0)):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1100, 160 + 90 * len(lines)), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1100, 70], fill=accent)
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf",
    ]
    arabic_candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]
    def font_for(text, size=40):
        pool = arabic_candidates if any("\u0600" <= ch <= "\u06ff" for ch in text) else candidates
        for c in pool:
            if os.path.exists(c):
                try:
                    return ImageFont.truetype(c, size)
                except Exception:
                    pass
        return ImageFont.load_default()
    d.text((30, 15), "SYNTHETIC SAMPLE", fill="white", font=font_for("SAMPLE", 36))
    y = 110
    for line in lines:
        d.text((40, y), line, fill=(20, 20, 20), font=font_for(line))
        y += 90
    img.save(path)


def build(target):
    os.makedirs(target, exist_ok=True)
    # Arabic document (Arabic filename)
    with open(os.path.join(target, "ميزانية-الرحلة.txt"), "w", encoding="utf-8") as f:
        f.write("ميزانية الرحلة إلى الأقصر وأسوان (بيانات تجريبية)\n"
                "تكلفة الفندق ثلاثة آلاف جنيه، وتذاكر القطار ألف جنيه، "
                "ومصاريف الأكل والمواصلات ألف وخمسمائة جنيه. "
                "إجمالي ميزانية السفر خمسة آلاف وخمسمائة جنيه.\n")
    with open(os.path.join(target, "عقد-العمل.md"), "w", encoding="utf-8") as f:
        f.write("# عقد عمل تجريبي\n\nبند الدفع: يتم دفع الراتب في نهاية كل شهر. "
                "بند الإجازات: واحد وعشرون يومًا سنويًا. "
                "هذا مستند تجريبي وليس عقدًا حقيقيًا.\n")
    # English PDF with page references
    make_pdf(os.path.join(target, "machine-learning-notes.pdf"), [
        ["Machine Learning Notes (synthetic sample)",
         "Introduction to supervised learning and datasets."],
        ["Linear regression predicts a continuous value.",
         "Gradient descent minimizes the loss function."],
        ["Logistic regression is used for classification.",
         "It outputs a probability using the sigmoid function.",
         "ROC-AUC measures ranking quality."],
    ])
    # DOCX Arabic/English mixed
    import docx
    doc = docx.Document()
    doc.add_heading("تقرير المشروع Project Report", level=1)
    doc.add_paragraph("معمارية النظام تعتمد على قاعدة بيانات محلية وفهرسة دلالية. "
                      "The system architecture uses a local database and semantic indexing.")
    doc.add_heading("النتائج Results", level=2)
    doc.add_paragraph("تحسنت سرعة البحث بعد إضافة الفهرس. Search speed improved after indexing.")
    doc.save(os.path.join(target, "project-report-تقرير.docx"))
    # Spreadsheet budget
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Budget"
    ws.append(["Item", "Cost EGP", "Category"])
    ws.append(["Hotel in Luxor", 3000, "Stay"])
    ws.append(["Train tickets", 1000, "Transport"])
    ws.append(["Museum tickets", 450, "Activities"])
    ws2 = wb.create_sheet("Notes")
    ws2.append(["Note", "Book the Nile cruise early"])
    wb.save(os.path.join(target, "trip-budget.xlsx"))
    with open(os.path.join(target, "sales-data.csv"), "w", encoding="utf-8") as f:
        f.write("product,units,revenue\ncoffee,120,5400\ntea,80,2400\njuice,200,6000\n")
    # Presentation
    from pptx import Presentation
    prs = Presentation()
    for title, body in [("Smart Trip Architecture", "Planner engine and ranking model"),
                        ("Evaluation Results", "ROC-AUC and recall on held-out data")]:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
    prs.save(os.path.join(target, "presentation.pptx"))
    # Code
    with open(os.path.join(target, "planner.py"), "w", encoding="utf-8") as f:
        f.write('"""Synthetic planner code."""\n\n\n'
                "def build_itinerary(days, budget):\n"
                '    """Build a day-by-day itinerary within a known ticket budget."""\n'
                "    return {'days': days, 'budget': budget}\n")
    # Screenshots / images for OCR
    make_image(os.path.join(target, "login-error-screenshot.png"),
               ["Login failed: invalid password", "Error code ERR-404",
                "Please try again"])
    make_image(os.path.join(target, "شهادة-تقدير.png"),
               ["شهادة تقدير", "تمنح هذه الشهادة إلى مصطفى أحمد",
                "تقديرا لجهوده في المشروع"], accent=(20, 90, 60))
    make_image(os.path.join(target, "sales-dashboard.png"),
               ["Sales dashboard", "Revenue chart by month", "Total revenue 13800"],
               accent=(20, 60, 140))
    # Duplicate + corrupted + archive
    shutil.copyfile(os.path.join(target, "ميزانية-الرحلة.txt"),
                    os.path.join(target, "ميزانية-الرحلة-نسخة.txt"))
    with open(os.path.join(target, "corrupted.pdf"), "wb") as f:
        f.write(b"%PDF-1.4 this is not really a pdf at all \x00\x01\x02")
    with zipfile.ZipFile(os.path.join(target, "archive.zip"), "w") as zf:
        zf.writestr("inside-note.txt",
                    "This note lives inside a ZIP archive about hotel booking confirmation.")
        zf.writestr("../evil.txt", "traversal attempt should be skipped")
    return target


QUERIES = [
    {"query": "ميزانية الرحلة إلى الأقصر", "relevant": ["ميزانية-الرحلة.txt", "ميزانية-الرحلة-نسخة.txt"], "type": "arabic"},
    {"query": "تكلفة السفر والإقامة في الفندق", "relevant": ["ميزانية-الرحلة.txt", "ميزانية-الرحلة-نسخة.txt", "trip-budget.xlsx"], "type": "arabic_semantic"},
    {"query": "بند الدفع في العقد", "relevant": ["عقد-العمل.md"], "type": "arabic"},
    {"query": "the PDF that explains logistic regression", "relevant": ["machine-learning-notes.pdf"], "type": "english_semantic"},
    {"query": "gradient descent loss function", "relevant": ["machine-learning-notes.pdf"], "type": "english_keyword"},
    {"query": "معمارية النظام والفهرسة الدلالية", "relevant": ["project-report-تقرير.docx"], "type": "arabic"},
    {"query": "system architecture local database", "relevant": ["project-report-تقرير.docx"], "type": "mixed"},
    {"query": "hotel cost in the budget spreadsheet", "relevant": ["trip-budget.xlsx"], "type": "english_semantic"},
    {"query": "revenue by product coffee tea", "relevant": ["sales-data.csv"], "type": "english_keyword"},
    {"query": "evaluation results ROC-AUC presentation", "relevant": ["presentation.pptx", "machine-learning-notes.pdf"], "type": "english"},
    {"query": "build_itinerary function budget", "relevant": ["planner.py"], "type": "code"},
    {"query": "هات السكرين اللي فيها خطأ تسجيل الدخول", "relevant": ["login-error-screenshot.png"], "type": "arabic_ocr"},
    {"query": "ERR-404", "relevant": ["login-error-screenshot.png"], "type": "exact_code_ocr"},
    {"query": "صورة الشهادة اللي فيها اسمي", "relevant": ["شهادة-تقدير.png"], "type": "arabic_ocr"},
    {"query": "sales dashboard revenue chart", "relevant": ["sales-dashboard.png", "sales-data.csv"], "type": "english_ocr"},
    {"query": "hotel booking confirmation inside archive", "relevant": ["archive.zip"], "type": "archive"},
    {"query": "machine-learning-notes.pdf", "relevant": ["machine-learning-notes.pdf"], "type": "exact_filename"},
    {"query": "وصفة كعكة الشوكولاتة بالمكسرات", "relevant": [], "type": "no_answer"},
]


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "sample_files")
    build(target)
    with open(os.path.join(BASE, "evaluation", "queries.json"), "w", encoding="utf-8") as f:
        os.makedirs(os.path.dirname(f.name), exist_ok=True)
        json.dump(QUERIES, f, ensure_ascii=False, indent=2)
    print("samples in", target, "files:", sorted(os.listdir(target)))
