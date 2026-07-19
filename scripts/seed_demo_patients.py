"""Seed demo patients + plans + expected_appointments for visual testing.

Populates ``data/csv/`` with 3 ready-to-use pacientes so an
operator can open the Streamlit app, click on a patient in
"Pacientes", land on their Ficha, and see the **Agenda por Mes
(visao por abas)** populated with the planned sessions the wizard
would have generated from a PDF.

Patients seeded:

- ``pat_demo_01`` (Ana Carolina) - 12 weekly Morpheus + 4 monthly
  BOTOX. issue_date = 2026-05-15 -> covers Mai/26..Ago/26.
- ``pat_demo_02`` (Beatriz Silva) - 10 bi-weekly Vitamina C + 6
  monthly Limpeza de Pele. issue_date = 2026-06-10 -> covers
  Jun/26..Dez/26.
- ``pat_demo_03`` (Carla Mendes) - 8 weekly Drenagem. issue_date
  = 2026-07-01 -> covers Jul/26..Ago/26.

Idempotent: running twice does not duplicate rows. The script
removes any pre-existing ``pat_demo_*`` rows (and their plan /
items / expected_appointments satellites) before re-inserting.

Tradeoff vs T9 (header-only CSVs for pytest): tests in
``tests/`` that assume empty patients.csv will now fail.
Re-truncate via the loop in ``scripts/test_T9.py`` (or the
``head -1`` + ``mv`` I run manually after) before running pytest.
"""
from __future__ import annotations

import pandas as pd

from src.data_layer import append_row, load_table
from src.pdf_importer.persist import _write_expected_appointments


# Patient 1: weekly Morpheus + monthly BOTOX
_ITEMS_PAT_01 = [
    {"plan_item_id": "item_morpheus_p01", "raw_name": "MORPHEUS (semanal)",
     "sessions_expected": 12, "periodicity_days": 7, "frequency_text": "Semanal"},
    {"plan_item_id": "item_botox_p01",    "raw_name": "BOTOX (mensal)",
     "sessions_expected": 4,  "periodicity_days": 30, "frequency_text": "Mensal"},
]

# Patient 2: biweekly Vitamina C + monthly Limpeza
_ITEMS_PAT_02 = [
    {"plan_item_id": "item_vitc_p02",     "raw_name": "Vitamina C (quinzenal)",
     "sessions_expected": 10, "periodicity_days": 14, "frequency_text": "Quinzenal"},
    {"plan_item_id": "item_limp_p02",     "raw_name": "Limpeza de Pele (mensal)",
     "sessions_expected": 6,  "periodicity_days": 30, "frequency_text": "Mensal"},
]

# Patient 3: weekly Drenagem only
_ITEMS_PAT_03 = [
    {"plan_item_id": "item_dren_p03",     "raw_name": "Drenagem (semanal)",
     "sessions_expected": 8,  "periodicity_days": 7, "frequency_text": "Semanal"},
]


def _upsert_patient(patient_id: str, name: str, age: int) -> None:
    append_row(
        "patients",
        {
            "patient_id": patient_id,
            "name": name,
            "normalized_name": name.lower(),
            "medical_record": None,
            "phone": "11999990000",
            "age": age,
            "sex": "F",
            "email": None,
            "goal_text": None,
            "created_at": pd.Timestamp("2026-05-15"),
        },
    )


def _upsert_plan(plan_id: str, patient_id: str, issue_date: pd.Timestamp) -> None:
    append_row(
        "treatment_plans",
        {
            "plan_id": plan_id,
            "patient_id": patient_id,
            "issue_date": issue_date,
            "notes": "Plano demo (seed_demo_patients.py)",
            "source_pdf": "demo.pdf",
            "created_at": issue_date,
        },
    )


def _upsert_items(plan_id: str, patient_id: str, items: list[dict], issue_date: pd.Timestamp) -> None:
    for it in items:
        append_row(
            "treatment_plan_items",
            {
                "plan_item_id": it["plan_item_id"],
                "plan_id": plan_id,
                "patient_id": patient_id,
                "raw_name": it["raw_name"],
                "sessions_expected": it["sessions_expected"],
                "periodicity_days": it["periodicity_days"],
                "frequency_text": it["frequency_text"],
                "raw_sessions": None,
                "issue_date": issue_date,
                "status": "em tratamento",
                "created_at": issue_date,
            },
        )


def _purge_demo_rows() -> None:
    """Idempotency: drop any rows in tables that the demo seed touches.

    We read/filter/write to keep only rows that are NOT part of the
    demo set — simpler than ``starts_with`` predicates against
    ``delete_rows`` (which is exact-match only). Touches the 4
    tables this seed writes to: ``patients``,
    ``treatment_plans``, ``treatment_plan_items``,
    ``expected_appointments``.
    """
    import pathlib

    csv_dir = pathlib.Path("data/csv")

    def _keep_non_demo(df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        if "patient_id" in df.columns:
            mask = ~df["patient_id"].astype(str).str.startswith(
                "pat_demo_", na=False
            )
            return df[mask]
        return df

    for table in (
        "patients",
        "treatment_plans",
        "treatment_plan_items",
        "expected_appointments",
    ):
        path = csv_dir / f"{table}.csv"
        if not path.exists():
            continue
        df = pd.read_csv(path)
        df = _keep_non_demo(df)
        # Preserve header even when filtering to zero rows.
        df.to_csv(path, index=False)


def _seed_one(
    patient_id: str, name: str, age: int,
    plan_id: str, issue_date: pd.Timestamp, items: list[dict],
) -> int:
    _upsert_patient(patient_id, name, age)
    _upsert_plan(plan_id, patient_id, issue_date)
    _upsert_items(plan_id, patient_id, items, issue_date)
    return _write_expected_appointments(
        plan_id=plan_id,
        patient_id=patient_id,
        items_with_ids=items,
        issue_date=issue_date,
        clear_existing=True,
        logger=None,
    )


def main() -> None:
    _purge_demo_rows()

    n1 = _seed_one(
        "pat_demo_01", "Ana Carolina Silva", 32,
        "plan_demo_01", pd.Timestamp("2026-05-15"), _ITEMS_PAT_01,
    )
    n2 = _seed_one(
        "pat_demo_02", "Beatriz Sousa", 28,
        "plan_demo_02", pd.Timestamp("2026-06-10"), _ITEMS_PAT_02,
    )
    n3 = _seed_one(
        "pat_demo_03", "Carla Mendes", 41,
        "plan_demo_03", pd.Timestamp("2026-07-01"), _ITEMS_PAT_03,
    )

    ea = load_table("expected_appointments")
    ea_demo = ea[ea["patient_id"].astype(str).str.startswith("pat_demo_")]

    print(f"")
    print(f"Seeded 3 demo patients + plans + expected_appointments.")
    print(f"  pat_demo_01 (Ana Carolina, 12 sem Morpheus + 4 mes BOTOX) -> {n1} rows")
    print(f"  pat_demo_02 (Beatriz Sousa, 10 quinzenal VitC + 6 mes Limpeza) -> {n2} rows")
    print(f"  pat_demo_03 (Carla Mendes, 8 sem Drenagem) -> {n3} rows")
    print(f"")
    print(f"Total expected_appointments rows: {len(ea_demo)} (idempotent re-seed safe)")
    print(f"")
    print(f"Para testar no app:")
    print(f"  1. .\\scripts\\dev_up.ps1")
    print(f"  2. http://localhost:8501 -> Pacientes -> click em qualquer 'pat_demo_*'")
    print(f"  3. Rolar ate 'Agenda por Mes (visao por abas)'")
    print(f"")
    print(f"Heads-up: rodar pytest agora vai falhar 18 testes que assumem CSV vazio.")
    print(f"Para rodar pytest depois: trunque data/csv/*.csv (head -1 + mv) ou corrija test_T9.")


if __name__ == "__main__":
    main()
