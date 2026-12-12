from __future__ import annotations

import os
from collections import Counter
from datetime import date
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "output" / "pdf" / "AGRINURSERY_Project_Structure.pdf"
EXCLUDED_DIRS = {
    ".git", ".aws", ".codex", ".agents", ".venv", "venv", "node_modules",
    "__pycache__", "tmp", "output",
}
BLUE = colors.HexColor("#174A3A")
GREEN = colors.HexColor("#236B4D")
MINT = colors.HexColor("#EAF4ED")
PALE = colors.HexColor("#F5F8F6")
INK = colors.HexColor("#1E2C25")
MUTED = colors.HexColor("#5E6D64")
LINE = colors.HexColor("#D6E1D9")
GOLD = colors.HexColor("#D6A646")


def snapshot() -> tuple[list[str], list[str], dict[str, int]]:
    files: list[str] = []
    dirs: list[str] = []
    files_by_top: Counter[str] = Counter()
    for current, names, filenames in os.walk(ROOT):
        current_path = Path(current)
        names[:] = sorted(name for name in names if name not in EXCLUDED_DIRS)
        rel_dir = current_path.relative_to(ROOT)
        for name in names:
            p = rel_dir / name
            dirs.append(p.as_posix())
        for filename in sorted(filenames):
            path = current_path / filename
            rel = path.relative_to(ROOT)
            relative = rel.as_posix()
            files.append(relative)
            top = rel.parts[0] if len(rel.parts) > 1 else "Project root"
            files_by_top[top] += 1
    return sorted(files), sorted(dirs), dict(files_by_top)


def tree_lines(selected_paths: set[str]) -> list[str]:
    lines = ["AGRINURSERY/"]

    def visit_entries(folder: Path, prefix: str) -> None:
        entries = []
        try:
            children = list(folder.iterdir())
        except OSError:
            children = []
        for item in children:
            if item.is_dir() and item.name in EXCLUDED_DIRS:
                continue
            relative = item.relative_to(ROOT).as_posix()
            if not any(
                selected == relative
                or selected.startswith(relative + "/")
                or relative.startswith(selected + "/")
                for selected in selected_paths
            ):
                continue
            entries.append(item)
        entries.sort(key=lambda item: (not item.is_dir(), item.name.casefold()))
        for index, item in enumerate(entries):
            last = index == len(entries) - 1
            connector = "`-- " if last else "|-- "
            display = item.name + ("/" if item.is_dir() else "")
            lines.append(prefix + connector + display)
            if item.is_dir():
                visit_entries(item, prefix + ("    " if last else "|   "))

    visit_entries(ROOT, "")
    return lines


def p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(text, style)


def make_styles():
    base = getSampleStyleSheet()
    return {
        "cover_title": ParagraphStyle(
            "CoverTitle", parent=base["Title"], fontName="Helvetica-Bold",
            fontSize=30, leading=35, textColor=colors.white, alignment=TA_LEFT,
            spaceAfter=9,
        ),
        "cover_sub": ParagraphStyle(
            "CoverSub", parent=base["Normal"], fontName="Helvetica",
            fontSize=12, leading=17, textColor=colors.HexColor("#E2EEE6"),
        ),
        "h1": ParagraphStyle(
            "H1", parent=base["Heading1"], fontName="Helvetica-Bold",
            fontSize=19, leading=23, textColor=BLUE, spaceBefore=0,
            spaceAfter=9,
        ),
        "h2": ParagraphStyle(
            "H2", parent=base["Heading2"], fontName="Helvetica-Bold",
            fontSize=11.3, leading=14, textColor=GREEN, spaceBefore=7,
            spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "Body", parent=base["BodyText"], fontName="Helvetica",
            fontSize=9, leading=13, textColor=INK, spaceAfter=5,
        ),
        "small": ParagraphStyle(
            "Small", parent=base["BodyText"], fontName="Helvetica",
            fontSize=7.8, leading=10.5, textColor=MUTED, spaceAfter=3,
        ),
        "table": ParagraphStyle(
            "Table", parent=base["BodyText"], fontName="Helvetica",
            fontSize=7.7, leading=10, textColor=INK,
        ),
        "table_bold": ParagraphStyle(
            "TableBold", parent=base["BodyText"], fontName="Helvetica-Bold",
            fontSize=7.8, leading=10, textColor=INK,
        ),
        "table_head": ParagraphStyle(
            "TableHead", parent=base["BodyText"], fontName="Helvetica-Bold",
            fontSize=8, leading=10, textColor=colors.white,
        ),
        "tree": ParagraphStyle(
            "Tree", parent=base["Code"], fontName="Courier",
            fontSize=6.7, leading=8.4, textColor=INK, leftIndent=1,
            rightIndent=1, spaceAfter=0,
        ),
        "center_small": ParagraphStyle(
            "CenterSmall", parent=base["BodyText"], fontName="Helvetica",
            fontSize=8, leading=10, textColor=MUTED, alignment=TA_CENTER,
        ),
    }


def styled_table(data, widths, header=True, row_bands=True, padd=6):
    table = Table(data, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    commands = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), padd),
        ("RIGHTPADDING", (0, 0), (-1, -1), padd),
        ("TOPPADDING", (0, 0), (-1, -1), padd),
        ("BOTTOMPADDING", (0, 0), (-1, -1), padd),
        ("GRID", (0, 0), (-1, -1), 0.35, LINE),
    ]
    if header:
        commands.append(("BACKGROUND", (0, 0), (-1, 0), BLUE))
    if row_bands:
        start = 1 if header else 0
        for row in range(start, len(data)):
            if (row - start) % 2 == 1:
                commands.append(("BACKGROUND", (0, row), (-1, row), PALE))
    table.setStyle(TableStyle(commands))
    return table


def page_chrome(canvas, doc):
    canvas.saveState()
    w, h = letter
    if doc.page > 1:
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.6)
        canvas.line(doc.leftMargin, h - 0.42 * inch, w - doc.rightMargin, h - 0.42 * inch)
        canvas.setFont("Helvetica-Bold", 7.4)
        canvas.setFillColor(BLUE)
        canvas.drawString(doc.leftMargin, h - 0.32 * inch, "AGRINURSERY AI  |  PROJECT STRUCTURE")
        canvas.setFont("Helvetica", 7.2)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(w - doc.rightMargin, h - 0.32 * inch, "Filesystem snapshot")
    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.6)
    canvas.line(doc.leftMargin, 0.43 * inch, w - doc.rightMargin, 0.43 * inch)
    canvas.setFont("Helvetica", 7.2)
    canvas.setFillColor(MUTED)
    canvas.drawString(doc.leftMargin, 0.28 * inch, "AGRINURSERY  |  Generated " + date.today().isoformat())
    canvas.drawRightString(w - doc.rightMargin, 0.28 * inch, f"Page {doc.page}")
    canvas.restoreState()


def directory_map(files_by_top: dict[str, int], file_total: int, dir_total: int, styles):
    groups = [
        ("backend", "FastAPI service, SQLite schema and migrations, route handlers, domain services, scripts, model artifacts, and local database."),
        ("frontend", "React and TypeScript application, UI components, CSS, Vite configuration, and generated production bundle."),
        ("firmware", "ESP32 Arduino sketches, shared buzzer controller, and local device secrets file."),
        ("docs", "API/domain notes and the user manual in Markdown, Word, and PDF formats."),
        (".vscode", "Workspace editor settings."),
        ("Project root", "README, API reference, launch script, and ignore rules."),
    ]
    rows = [[p("Area", styles["table_head"]), p("What is here", styles["table_head"]), p("Files", styles["table_head"])]]
    for area, description in groups:
        rows.append([p(area, styles["table_bold"]), p(description, styles["table"]), p(str(files_by_top.get(area, 0)), styles["table"])])
    rows.append([p("Snapshot total", styles["table_bold"]), p(f"Included files: {file_total}. Included directories: {dir_total}.", styles["table"]), p(str(file_total), styles["table"])])
    return styled_table(rows, [1.05 * inch, 4.95 * inch, 0.55 * inch])


def main():
    files, dirs, files_by_top = snapshot()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    styles = make_styles()
    doc = SimpleDocTemplate(
        str(OUT), pagesize=letter, title="AgriNursery AI - Actual Project Structure",
        author="AgriNursery AI project documentation",
        subject="On-disk folder and file inventory",
        leftMargin=0.62 * inch, rightMargin=0.62 * inch,
        topMargin=0.65 * inch, bottomMargin=0.62 * inch,
    )
    story = []
    story.append(Spacer(1, 0.62 * inch))
    cover = Table([
        [p("AgriNursery AI", styles["cover_title"])],
        [p("Actual project structure", styles["cover_sub"])],
        [p("A complete file and folder map of the current workspace snapshot", styles["cover_sub"])],
    ], colWidths=[6.4 * inch], rowHeights=[0.72 * inch, 0.35 * inch, 0.55 * inch])
    cover.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), BLUE),
        ("BOX", (0, 0), (-1, -1), 0, BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 25),
        ("RIGHTPADDING", (0, 0), (-1, -1), 25),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(cover)
    story.append(Spacer(1, 0.30 * inch))
    story.append(p(f"Snapshot date: {date.today().isoformat()}<br/>Workspace: {ROOT}", styles["body"]))
    story.append(Spacer(1, 0.1 * inch))
    story.append(p("What the project is", styles["h2"]))
    story.append(p(
        "AgriNursery AI is a local-network nursery monitoring system. An ESP32 sends sensor readings to a FastAPI service, the service validates and stores them in SQLite, and a React dashboard reads the API. The workspace also contains firmware, model artifacts, operating scripts, and user and developer documentation.",
        styles["body"],
    ))
    story.append(p("Snapshot contents", styles["h2"]))
    story.append(directory_map(files_by_top, len(files), len(dirs), styles))
    story.append(Spacer(1, 9))
    story.append(p(
        "This inventory lists every file in the project tree except installed dependency folders, Python bytecode caches, temporary PDF tooling, output deliverables, and local workspace metadata. Those excluded local folders are named in the scope note near the end. Credential and database files are listed by path only; their contents are not included.",
        styles["small"],
    ))

    story.append(PageBreak())
    story.append(p("1. Architecture and data flow", styles["h1"]))
    story.append(p("The folders line up with the system's runtime path and its operator workflow.", styles["body"]))
    arch = [
        [p("ESP32 DEVICE", styles["table_head"]), p("BACKEND API", styles["table_head"]), p("WEB DASHBOARD", styles["table_head"])],
        [p("DHT11 temperature/humidity<br/>Soil ADC and buzzer<br/>Arduino firmware", styles["table"]),
         p("FastAPI routers and services<br/>Validation, assessments, alerts<br/>SQLite persistence", styles["table"]),
         p("React + TypeScript<br/>Vite development/build server<br/>Charts and nursery UI", styles["table"])],
        [p("Telemetry over Wi-Fi", styles["center_small"]), p("REST endpoints + SQLite", styles["center_small"]), p("HTTP requests + rendered views", styles["center_small"])],
    ]
    arch_table = Table(arch, colWidths=[2.17 * inch] * 3, rowHeights=[0.31 * inch, 0.78 * inch, 0.35 * inch])
    arch_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BLUE),
        ("BACKGROUND", (0, 1), (-1, 1), MINT),
        ("BACKGROUND", (0, 2), (-1, 2), PALE),
        ("BOX", (0, 0), (-1, -1), 0.8, LINE),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(arch_table)
    story.append(Spacer(1, 12))
    story.append(p("Top-level folders and files", styles["h2"]))
    root_rows = [
        [p("Path", styles["table_head"]), p("Role in the project", styles["table_head"])],
        [p("backend/", styles["table_bold"]), p("API, services, storage schema, database, model files, and backend scripts.", styles["table"])],
        [p("frontend/", styles["table_bold"]), p("React application, TypeScript sources, styles, Vite setup, and built distribution files.", styles["table"])],
        [p("firmware/", styles["table_bold"]), p("Primary ESP32 firmware plus a separate single-sketch variant.", styles["table"])],
        [p("docs/", styles["table_bold"]), p("User manual and crop/germination/API documentation.", styles["table"])],
        [p(".vscode/", styles["table_bold"]), p("Editor settings used in this workspace.", styles["table"])],
        [p("README.md, API.md, start.ps1, .gitignore", styles["table_bold"]), p("Setup instructions, API reference, one-command local launch, and ignore rules.", styles["table"])],
    ]
    story.append(styled_table(root_rows, [2.05 * inch, 4.45 * inch]))
    story.append(Spacer(1, 10))
    story.append(p("Runtime sequence", styles["h2"]))
    story.append(p(
        "1) Firmware samples the sensors and posts telemetry.  2) FastAPI validates the message, runs service logic, and stores rows in SQLite.  3) The browser calls API endpoints and renders dashboard, crop, batch, history, and settings screens.  4) `npm run build` writes the production frontend files to `frontend/dist/`.",
        styles["body"],
    ))

    story.append(PageBreak())
    story.append(p("2. Backend map", styles["h1"]))
    story.append(p("The backend is a Python FastAPI application organized around routes, shared services, and SQLite persistence.", styles["body"]))
    backend_rows = [
        [p("Path", styles["table_head"]), p("Purpose", styles["table_head"])],
        [p("backend/run.py", styles["table_bold"]), p("Local API entry point used by the setup instructions.", styles["table"])],
        [p("backend/app/main.py", styles["table_bold"]), p("Creates the FastAPI app, initializes the database at startup, attaches routers and middleware, and exposes health/overview responses.", styles["table"])],
        [p("backend/app/config.py", styles["table_bold"]), p("Reads environment-backed host, URL, database, model, device, and monitoring settings.", styles["table"])],
        [p("backend/app/db.py", styles["table_bold"]), p("SQLite schema, idempotent initialization, migrations, settings access, and connection/commit handling.", styles["table"])],
        [p("backend/app/schemas.py", styles["table_bold"]), p("Pydantic request and response validation types.", styles["table"])],
        [p("backend/app/routers/", styles["table_bold"]), p("HTTP endpoints grouped by telemetry, analytics, crop/plant management, germination, calibration, device operations, and settings.", styles["table"])],
        [p("backend/app/services/", styles["table_bold"]), p("Business rules for sensors, alerts, AI readiness, plant assessment, and germination pattern estimates.", styles["table"])],
        [p("backend/scripts/", styles["table_bold"]), p("Model-training utility, isolated integration checks, and local telemetry helper.", styles["table"])],
        [p("backend/requirements.txt", styles["table_bold"]), p("Python package requirements for the API and model tooling.", styles["table"])],
    ]
    story.append(styled_table(backend_rows, [1.7 * inch, 4.8 * inch]))
    story.append(Spacer(1, 8))
    story.append(p("Router files", styles["h2"]))
    router_rows = [
        [p("File", styles["table_head"]), p("Responsibility", styles["table_head"])],
        [p("telemetry.py", styles["table_bold"]), p("Sensor ingestion, latest readings, and telemetry history.", styles["table"])],
        [p("management.py", styles["table_bold"]), p("Crops, batches, growth observations, and research export.", styles["table"])],
        [p("plants.py / pechay.py", styles["table_bold"]), p("Crop profiles, environmental assessments, and germination estimate/history routes; Pechay compatibility endpoints.", styles["table"])],
        [p("operations.py / analytics.py", styles["table_bold"]), p("Alerts, model readiness, prediction history, and reporting summaries.", styles["table"])],
        [p("calibration.py / settings.py", styles["table_bold"]), p("Soil calibration lifecycle and validated system settings.", styles["table"])],
    ]
    story.append(styled_table(router_rows, [1.7 * inch, 4.8 * inch]))

    story.append(PageBreak())
    story.append(p("3. Frontend and firmware", styles["h1"]))
    story.append(p("The frontend is a Vite-served React SPA. Firmware is maintained separately in Arduino sketches.", styles["body"]))
    frontend_rows = [
        [p("Path", styles["table_head"]), p("Purpose", styles["table_head"])],
        [p("frontend/src/App.tsx", styles["table_bold"]), p("App shell, navigation sections, and route/page selection.", styles["table"])],
        [p("frontend/src/views.tsx", styles["table_bold"]), p("Dashboard and management screens, including crops, batches, growth, estimates, alerts, history, and settings.", styles["table"])],
        [p("frontend/src/api.ts", styles["table_bold"]), p("Typed HTTP client functions and CSV download helper.", styles["table"])],
        [p("frontend/src/hooks.ts", styles["table_bold"]), p("Reusable polling and data-loading state for visible pages.", styles["table"])],
        [p("frontend/src/types.ts / environment.ts", styles["table_bold"]), p("Shared TypeScript data types and environment/display helpers.", styles["table"])],
        [p("frontend/src/components/", styles["table_bold"]), p("Shared UI primitives, history charts, and Three.js nursery scene.", styles["table"])],
        [p("frontend/src/*.css", styles["table_bold"]), p("Global theme and page-specific navigation, table, scene shortcut, and layout styles.", styles["table"])],
        [p("frontend/package.json", styles["table_bold"]), p("NPM scripts and React, Vite, charting, icon, and Three.js dependencies.", styles["table"])],
        [p("frontend/vite.config.ts / tsconfig.json", styles["table_bold"]), p("Vite dev/build setup and TypeScript project configuration.", styles["table"])],
        [p("frontend/dist/", styles["table_bold"]), p("Generated production bundle: HTML entry plus hashed CSS/JS chunks.", styles["table"])],
    ]
    story.append(styled_table(frontend_rows, [2.15 * inch, 4.35 * inch]))
    story.append(Spacer(1, 8))
    story.append(p("Firmware", styles["h2"]))
    fw_rows = [
        [p("Path", styles["table_head"]), p("Purpose", styles["table_head"])],
        [p("firmware/AgriNurseryESP32/AgriNurseryESP32.ino", styles["table_bold"]), p("Primary ESP32 sketch for Wi-Fi telemetry, DHT11, soil ADC, device config, and buzzer behavior.", styles["table"])],
        [p("firmware/AgriNurseryESP32/BuzzerController.h", styles["table_bold"]), p("Shared buzzer state/timing controller used by the main sketch.", styles["table"])],
        [p("firmware/AgriNurseryESP32/secrets.h", styles["table_bold"]), p("Local credential/config file. Its values are intentionally not included in this PDF.", styles["table"])],
        [p("firmware/AgriNurseryESP32_Single/AgriNurseryESP32_Single.ino", styles["table_bold"]), p("Separate single-sketch firmware variant.", styles["table"])],
    ]
    story.append(styled_table(fw_rows, [3.1 * inch, 3.4 * inch]))

    story.append(PageBreak())
    story.append(p("4. Data, model files, and documentation", styles["h1"]))
    data_rows = [
        [p("Path", styles["table_head"]), p("What it contains", styles["table_head"]), p("Handling note", styles["table_head"])],
        [p("backend/data/agrinursery.db", styles["table_bold"]), p("Current SQLite database file used by the default backend configuration.", styles["table"]), p("Path only; database contents are not embedded.", styles["table"])],
        [p("backend/models/", styles["table_bold"]), p("Training notebook, CSV datasets, serialized model artifacts, and placeholder file.", styles["table"]), p("File names only; model/data contents are not embedded.", styles["table"])],
        [p("backend/.env / backend/.env.example", styles["table_bold"]), p("Local backend environment file and its template.", styles["table"]), p("Names only; environment values are omitted.", styles["table"])],
        [p("docs/AgriNursery_AI_User_Manual.*", styles["table_bold"]), p("User manual source in Markdown plus Word and PDF versions.", styles["table"]), p("Included as files in the inventory.", styles["table"])],
        [p("docs/GERMINATION_ESTIMATION.md", styles["table_bold"]), p("Germination estimator method, scope, and references.", styles["table"]), p("Source documentation.", styles["table"])],
        [p("docs/PLANT_GERMINATION.md", styles["table_bold"]), p("Plant-specific germination profile documentation.", styles["table"]), p("Source documentation.", styles["table"])],
        [p("API.md / README.md", styles["table_bold"]), p("HTTP API reference and project setup/operations guide.", styles["table"]), p("Root-level project docs.", styles["table"])],
    ]
    story.append(styled_table(data_rows, [1.65 * inch, 2.85 * inch, 2.0 * inch]))
    story.append(Spacer(1, 10))
    story.append(p("Backend scripts", styles["h2"]))
    story.append(p(
        "`backend/scripts/` contains the real-data model training utility, separate checks for buzzer mode, crop catalog, and plant germination, and the telemetry helper. The script names are included in the full tree. The repository has no separate top-level `tests/` folder in this snapshot; these checks are stored under `backend/scripts/`.",
        styles["body"],
    ))
    story.append(p("Generated and local-only folders", styles["h2"]))
    story.append(p(
        "The checked-in project folders are shown in the appendix. Installed packages under `frontend/node_modules/` and `backend/.venv/`, Python `__pycache__/`, workspace metadata (`.git/`, `.aws/`, `.codex/`, `.agents/`), and this PDF's temporary/output folders are excluded from the full file tree. These are machine-local dependencies, caches, or work products rather than application source. The file tree includes the current generated `frontend/dist/` bundle and `frontend/tsconfig.tsbuildinfo` because they are present in the workspace snapshot.",
        styles["body"],
    ))
    story.append(p("Inventory privacy note", styles["h2"]))
    story.append(p(
        "This document reports paths and roles. It does not copy `.env`, `secrets.h`, SQLite rows, notebook cells, CSV contents, or model weights into the PDF.",
        styles["body"],
    ))

    story.append(PageBreak())
    story.append(p("Appendix A. Complete included file tree (1 of 2)", styles["h1"]))
    story.append(p(f"All included paths are listed across these two pages ({len(files)} files total). This part covers workspace settings, backend application/data/model files, and docs.", styles["small"]))
    story.append(Spacer(1, 5))
    story.append(Preformatted("\n".join(tree_lines({".vscode", "backend/app", "backend/data", "backend/models", "backend/.env", "backend/.env.example", "backend/.gitignore", "backend/requirements.txt", "backend/run.py", "docs"})), styles["tree"], maxLineLength=120))

    story.append(PageBreak())
    story.append(p("Appendix A. Complete included file tree (2 of 2)", styles["h1"]))
    story.append(p("This part covers backend scripts, firmware, the frontend, and root-level files. Paths are from the same filesystem snapshot.", styles["small"]))
    story.append(Spacer(1, 5))
    story.append(Preformatted("\n".join(tree_lines({"backend/scripts", "firmware", "frontend", ".gitignore", "API.md", "README.md", "start.ps1"})), styles["tree"], maxLineLength=120))

    doc.build(story, onFirstPage=page_chrome, onLaterPages=page_chrome)
    print(f"PDF: {OUT}")
    print(f"Included files: {len(files)}; included directories: {len(dirs)}")
    print("File paths:")
    for item in files:
        print("  " + item)


if __name__ == "__main__":
    main()
