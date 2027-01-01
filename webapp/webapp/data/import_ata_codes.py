"""Import the S7 AtaCodeColorOperator dictionary through Quack."""

import argparse
import csv
from pathlib import Path

from .quack import connect_remote, execute_remote, sql_literal, transaction

CREATE_SQL = """CREATE TABLE IF NOT EXISTS ata_codes (
    operator VARCHAR NOT NULL,
    ata_code VARCHAR NOT NULL,
    description VARCHAR NOT NULL,
    color VARCHAR NOT NULL,
    group_name VARCHAR NOT NULL,
    PRIMARY KEY (operator, ata_code)
)"""

# The export supplies descriptions, not groups. Map exact S7 codes, not ranges.
GROUPS = {
    "Промывки": "206 207 208 209 210 330 331 332 333 340 341 342 343",
    "Вентилятор": "201 202 203 204 205 277",
    "EGT и ITT": "220 221 222 223 224 225 226 227 383 384 385",
    "VBV и VSV": "113 114 115 116 120 121 241 242 243 244 245",
    "Маслосистема": "162 163 165 281 282 283 285 286 287 289 500 501 502 503 504 505 506 507 508 509",
    "Топливная система": "130 153 166 167 168 228 229 318 322 323 387 388 389",
    "Управление и зажигание": "110 131 141 150 151 152 231 233 430 431 440",
    "Отбор воздуха и СКВ": "178 179 180 181 182 183 184 185 325 326 327 328",
    "Противообледенение": "186 187 315 316",
    "Вибрация": "270 271 272 273 274",
    "Обороты и момент": (
        "211 212 213 216 217 218 355 356 357 359 360 361 363 364 365 "
        "367 368 369 371 372 373 375 376 377 379 380 381"
    ),
    "Турбина и зазоры": "263 264 265 393 394 395 396 397 398",
    "Датчики двигателя": "262 266 267 268 311 350 391",
    "Воздушные параметры": "290 291 292 345 346 347 348 351 352 353",
    "ВСУ": "400 401",
    "Повреждения и остановы": "101 102 103 320 420 421",
    "Запросы ECM": "100 108",
    "Регистрация данных": "310 410",
    "Прочее": "300",
}


def read_codes(path: Path) -> dict[str, tuple[str, str, str]]:
    groups = {code: name for name, codes in GROUPS.items() for code in codes.split()}
    rows = {}
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        for row in reader:
            code = (row.get("ata_code") or "").strip()
            description = (row.get("description") or "").strip()
            color = (row.get("color") or "").strip()
            if row.get("operator") != "S7" or not code or not description or not color:
                raise ValueError(f"Invalid S7 dictionary row at line {reader.line_num}")
            if code in rows:
                raise ValueError(f"Duplicate ATA code: {code}")
            if code not in groups:
                raise ValueError(f"Assign a group to ATA code {code} before importing")
            rows[code] = (description, color, groups[code])
    if not rows:
        raise ValueError("Empty ATA dictionary")
    return rows


def import_codes(path: Path) -> int:
    rows = read_codes(path)
    values = ",".join(
        "(" + ", ".join(map(sql_literal, ("S7", code, *details))) + ")"
        for code, details in rows.items()
    )
    with connect_remote(read_only=False) as db:
        execute_remote(db, CREATE_SQL)
        with transaction(db):
            execute_remote(
                db,
                f"""INSERT INTO ata_codes (operator, ata_code, description, color, group_name)
                VALUES {values} ON CONFLICT (operator, ata_code) DO UPDATE SET
                    description = excluded.description, color = excluded.color,
                    group_name = excluded.group_name""",
            )
            stored = execute_remote(
                db,
                "SELECT ata_code, description, color, group_name FROM ata_codes WHERE operator = 'S7'",
            ).fetchall()
            if not {(code, *details) for code, details in rows.items()}.issubset(
                stored
            ):
                raise ValueError("ATA dictionary verification failed")
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    print(f"Imported {import_codes(parser.parse_args().csv)} S7 ATA codes")
