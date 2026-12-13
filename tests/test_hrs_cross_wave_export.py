"""Exercise independent HRS transport through recovery, output and R preflight."""
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hrs_export_contract import (CROSS_WAVE_FILES, TRACKER_FILE, TRACKER_FILES, TRACKER_DEFAULTS,
                                 cross_wave_member, validate_package)
from recover_dbcodebook_export import inspect_archive, validate_data_members

CORE = "HRS_CORE_INTERVIEW_PHYSICAL_HEALTH_RESPONDENT"
PERSON = ["ID", "HHID", "PN", "Wave_id"]
OTHER = ["Other_Person_ID", "Wave_id", "HHID", "LOPN", "STORY"]
DEFAULTS = ["OVHHID", "OVPN", "OVRESULT", "OVYEAR"]
assert {family for family, kind in CROSS_WAVE_FILES.items() if kind == "uniqOtherID"} == {
    "MERGE_VARIABLES_AHEAD_LONGITUDINAL_PERSON_LINKAGE_HISTORIES_PERSON_LINKAGE_HISTORY",
    "MERGE_VARIABLES_CODA_AND_WAR_BABIES_LONGITUDINAL_PERSON_LINKAGE_HISTORIES_PERSON_LINKAGE_HISTORY",
    "MERGE_VARIABLES_HRS_LONGITUDINAL_PERSON_LINKAGE_HISTORIES_PERSON_LINKAGE_HISTORY",
}


def write(directory, name, fields, rows):
    with (directory / name).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def source(family, alias, kind="uniqPersonID"):
    return {"Variable": f"X ({family})", "Base_Variable": "X", "newname": alias, "File type": kind}


def fixture(directory, families=None, core=True):
    families = families or {TRACKER_FILE: "uniqPersonID"}
    dictionary = []
    if core:
        dictionary.append(source(CORE, "direct"))
        write(directory, "raw_data.csv", PERSON + ["direct"], [
            dict(zip(PERSON + ["direct"], ["2012|001234|010", "001234", "010", "2012", "YES"]))])
    for index, (family, kind) in enumerate(families.items()):
        alias = f"v_{index}"
        dictionary.append(source(family, alias, kind))
        identifiers = PERSON if kind == "uniqPersonID" else OTHER
        values = (["1992-2022|001234|010", "001234", "010", "1992-2022"] if kind == "uniqPersonID"
                  else ["1992-2022|001234|010|01", "1992-2022", "001234", "010", "01"])
        columns = identifiers + (DEFAULTS if family in TRACKER_FILES else []) + [alias]
        row = dict(zip(identifiers, values))
        if family in TRACKER_FILES:
            row.update(dict(zip(DEFAULTS, ["000000", "000", "Not one of the HRS or AHEAD Overlap cases", ""])))
        row[alias] = "1"
        write(directory, cross_wave_member(family), columns, [row])
    write(directory, "raw_codebook.csv", ["Variable", "Base_Variable", "newname", "File type"], dictionary)
    return dictionary


def rejects(action):
    try:
        action()
    except (ValueError, SystemExit):
        return
    raise AssertionError("Invalid HRS source package accepted")


def output_check(directory, expected, accepted):
    report = directory / "output.json"
    subprocess.run([sys.executable, str(ROOT / "scripts/check_definition_output.py"),
                    "--formal-dir", str(directory), "--db", "hrs", "--raw-vars", ",".join(expected),
                    "--report", str(report)], capture_output=True, text=True, encoding="utf-8")
    checks = json.loads(report.read_text(encoding="utf-8"))["checks"]
    for name in ("HRS source-file contracts", "raw_data header"):
        matches = [item for item in checks if item["check"] == name]
        assert matches and matches[0]["ok"] == accepted, (name, checks)


with tempfile.TemporaryDirectory() as temp:
    directory = Path(temp)
    dictionary = fixture(directory, CROSS_WAVE_FILES)
    expected = [row["newname"] for row in dictionary]
    contract = validate_package(directory, expected_vars=expected, allow_merged=False)
    assert len(contract["files"]) == len(CROSS_WAVE_FILES) + 1
    assert contract["tracker_defaults"] == sorted(TRACKER_DEFAULTS)
    assert all("RowIndex" not in row["header"] for row in contract["files"].values())
    assert validate_data_members(directory, list(contract["files"]), expected, "hrs") == contract["files"]
    # A unique-other file retains its actual primary key and complete identity.
    other = next(f for f, kind in CROSS_WAVE_FILES.items() if kind == "uniqOtherID")
    other_path = directory / cross_wave_member(other)
    original = other_path.read_text(encoding="utf-8")
    other_path.write_text(original + original.splitlines()[-1] + "\n", encoding="utf-8")
    rejects(lambda: validate_package(directory))
    other_path.write_text(original, encoding="utf-8")
    archive = directory / "export.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        for name in [*contract["files"], "raw_codebook.csv"]:
            handle.write(directory / name, name)
    assert len(inspect_archive(archive, expected, "hrs")["data"]) == len(CROSS_WAVE_FILES) + 1
    output_check(directory, expected, True)
    # The globally selected alias is still invalid when placed in another family.
    tracker = directory / cross_wave_member(TRACKER_FILE)
    text = tracker.read_text(encoding="utf-8")
    tracker.write_text(text.replace(",OVPN,", ",wrong_column,"), encoding="utf-8")
    rejects(lambda: validate_package(directory))
    output_check(directory, expected, False)
    tracker.write_text(text, encoding="utf-8")
    first = directory / cross_wave_member(next(f for f in CROSS_WAVE_FILES if f != TRACKER_FILE))
    first_text = first.read_text(encoding="utf-8")
    first.write_text(first_text.replace(",v_", ",unknown_", 1), encoding="utf-8")
    rejects(lambda: validate_package(directory))
    first.write_text(first_text, encoding="utf-8")
    dictionary[1]["File type"] = "rePersonID"
    write(directory, "raw_codebook.csv", list(dictionary[0]), dictionary)
    rejects(lambda: validate_package(directory))

with tempfile.TemporaryDirectory() as temp:
    directory = Path(temp)
    dictionary = fixture(directory)
    tracker = directory / cross_wave_member(TRACKER_FILE)
    row = next(csv.DictReader(tracker.open(encoding="utf-8")))
    tracker.unlink()
    columns = PERSON + DEFAULTS + ["direct", "v_0"]
    row["direct"] = ""
    write(directory, "raw_data.csv", columns, [row])
    assert validate_package(directory)["layout"] == "merged_person"
    rejects(lambda: validate_package(directory, allow_merged=False))
    write(directory, "raw_data.csv", columns, [row, row])
    rejects(lambda: validate_package(directory))

with tempfile.TemporaryDirectory() as temp:
    directory = Path(temp)
    dictionary = fixture(directory)
    record = {"database": "HRS", "source_groups": [
        {"source_identities": [row["Variable"]], "raw_variables": [row["newname"]]} for row in dictionary] + [
        {"source_identities": [f"{name} ({TRACKER_FILE})"], "raw_variables": [name]} for name in DEFAULTS]}
    record_path = directory / "record.json"
    record_path.write_text(json.dumps(record), encoding="utf-8")
    rscript = os.environ.get("RSCRIPT") or shutil.which("Rscript")
    if not rscript:
        raise RuntimeError("Rscript is required for HRS raw-read validation")
    readers = ['dt <- read.csv("raw_data.csv", colClasses=c(HHID="character",PN="character"))',
               'name_z <- read.csv("raw_codebook.csv")',
               f'tracker <- read.csv("{cross_wave_member(TRACKER_FILE)}", colClasses=c(HHID="character",PN="character",OVHHID="character",OVPN="character"))']

    def rcheck(lines, accepted):
        code = "Sys.setenv(DBCODEBOOK_DEFINITION_SKILL_ROOT=" + json.dumps(str(ROOT)) + ")\n"
        code += "source(" + json.dumps(str(ROOT / "scripts/check_public_raw_reads.R")) + ")\n"
        code += "check_public_raw_reads(c(" + ",".join(json.dumps(x) for x in lines) + "),\"HRS\"," + json.dumps(str(directory)) + "," + json.dumps(str(record_path)) + ")\n"
        script = directory / "reader.R"
        script.write_text(code, encoding="utf-8")
        result = subprocess.run([rscript, "--vanilla", str(script)], capture_output=True, text=True, encoding="utf-8")
        assert (result.returncode == 0) == accepted, result.stdout + result.stderr

    rcheck(readers, True)
    rcheck(readers[:2], False)
    rcheck([x.replace('PN="character",OVHHID', 'PN="numeric",OVHHID') for x in readers], False)
    rcheck([x.replace('PN="character"))', 'PN="character",OVPN="character"))') for x in readers], False)
    record["source_groups"][1]["source_identities"] = ["X (WRONG_FAMILY)"]
    record_path.write_text(json.dumps(record), encoding="utf-8")
    rcheck(readers, False)

with tempfile.TemporaryDirectory() as temp:
    directory = Path(temp)
    other = next(f for f, kind in CROSS_WAVE_FILES.items() if kind == "uniqOtherID")
    dictionary = fixture(directory, {other: "uniqOtherID"}, core=False)
    record_path = directory / "record.json"
    record_path.write_text(json.dumps({"database": "HRS", "source_groups": [
        {"source_identities": [dictionary[0]["Variable"]], "raw_variables": ["v_0"]}]}), encoding="utf-8")
    readers = ['name_z <- read.csv("raw_codebook.csv")',
               f'history <- read.csv("{cross_wave_member(other)}", colClasses=c(HHID="character",LOPN="character",STORY="character"))']
    rcheck(readers, True)
    rcheck([line.replace('LOPN="character",', '') for line in readers], False)
    assert validate_package(directory)["files"][cross_wave_member(other)]["identity_columns"] == OTHER

with tempfile.TemporaryDirectory() as temp:
    directory = Path(temp)
    fixture(directory, core=False)
    assert not (directory / "raw_data.csv").exists()
    output_check(directory, ["v_0"], True)

print(f"HRS_CROSS_WAVE_EXPORT_PASS: {len(CROSS_WAVE_FILES)} unique sources, scoped defaults, recovery/output/R reads and legacy comparison")
