#!/usr/bin/env python3
"""Deterministic BOM lint, independent of KiCad.

This is the Milestone 2 demonstration of the executor contract: JSON on stdin,
one JSON evidence object on stdout, stdlib only. It catches the BOM defects that
would otherwise reach ERC/BOM export later.
"""

import json
import sys

SCHEMA_VERSION = "thor.evidence.v1"
TOOL = "thor_lint_bom"
LIBRARY_VERSION = "hermod-thor-bom-lint@0.1.0"


def add_error(errors, code, message, ref_des=None):
    entry = {"code": code, "message": message}
    if ref_des is not None:
        entry["refDes"] = ref_des
    errors.append(entry)


def lint(components):
    errors = []
    normalized = []
    seen = set()

    if not isinstance(components, list):
        add_error(errors, "INVALID_COMPONENTS", "components must be an array.")
        return errors, normalized, 0

    for index, raw in enumerate(components):
        if not isinstance(raw, dict):
            add_error(errors, "INVALID_COMPONENT", f"components[{index}] must be an object.")
            continue

        ref = raw.get("refDes")
        valid_ref = isinstance(ref, str) and bool(ref.strip())
        ref_des = ref.strip().upper() if valid_ref else f"#{index}"
        if not valid_ref:
            add_error(errors, "MISSING_REF", f"components[{index}] is missing refDes.")
        elif ref_des in seen:
            add_error(errors, "DUPLICATE_REF", f"Duplicate refDes {ref_des}.", ref_des)
        else:
            seen.add(ref_des)

        mpn = raw.get("mpn")
        if not isinstance(mpn, str) or not mpn.strip():
            add_error(
                errors,
                "MISSING_MPN",
                f"{ref_des} is missing mpn.",
                ref_des if valid_ref else None,
            )
            mpn_out = ""
        else:
            mpn_out = mpn.strip()

        quantity = raw.get("quantity", 1)
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            add_error(
                errors,
                "INVALID_QUANTITY",
                f"{ref_des} quantity must be a positive integer.",
                ref_des if valid_ref else None,
            )
            quantity_out = 0
        else:
            quantity_out = quantity

        category = raw.get("category")
        if category is not None and not isinstance(category, str):
            add_error(
                errors,
                "INVALID_CATEGORY",
                f"{ref_des} category must be a string when present.",
                ref_des if valid_ref else None,
            )
            category_out = None
        else:
            category_out = category

        normalized.append(
            {
                "refDes": ref_des,
                "mpn": mpn_out,
                "quantity": quantity_out,
                "category": category_out,
                "validRef": valid_ref,
            }
        )

    normalized.sort(key=lambda row: (0 if row["validRef"] else 1, row["refDes"]))
    total_quantity = sum(row["quantity"] for row in normalized)
    return errors, normalized, total_quantity


def main() -> int:
    raw = sys.stdin.read().strip() or "{}"
    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(
            json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "passed": False,
                    "tool": TOOL,
                    "library_version": LIBRARY_VERSION,
                    "evidence": [{"kind": "input", "detail": "stdin was not valid JSON."}],
                    "errors": [{"code": "INVALID_INPUT", "message": str(exc)}],
                    "details": {},
                },
                ensure_ascii=False,
            )
        )
        return 2

    components = request.get("components") if isinstance(request, dict) else None
    errors, normalized, total_quantity = lint(components)

    payload = {
        "schema_version": SCHEMA_VERSION,
        "passed": not errors,
        "tool": TOOL,
        "library_version": LIBRARY_VERSION,
        "evidence": [
            {
                "kind": "ruleset",
                "detail": "refDes presence and uniqueness, mpn presence, positive integer quantity, category type.",
            },
            {
                "kind": "count",
                "detail": f"Checked {len(components) if isinstance(components, list) else 0} component(s).",
            },
            {
                "kind": "normalized",
                "detail": f"Produced {len(normalized)} row(s) with total quantity {total_quantity}.",
            },
        ],
        "errors": errors,
        "details": {
            "component_count": len(components) if isinstance(components, list) else 0,
            "normalized": normalized,
            "total_quantity": total_quantity,
            "ruleset": "bom-lint-v1",
        },
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
