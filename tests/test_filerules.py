from nameblur.filerules import Rule, load_rules, name_hints, save_rules

CC_RULE = Rule(
    name="cc calls",
    pattern="{date}_{call_type}_{patient_first}_{patient_last_initial}_{cc_first}",
    replacements={"patient_first": "the patient", "cc_first": "CC"},
)


def test_rule_matches_and_captures():
    captured = CC_RULE.match("20Apr2026_ccm01_Sehaj_G_Bob")
    assert captured == {
        "date": "20Apr2026",
        "call_type": "ccm01",
        "patient_first": "Sehaj",
        "patient_last_initial": "G",
        "cc_first": "Bob",
    }


def test_rule_rejects_wrong_token_count():
    assert CC_RULE.match("20Apr2026_ccm01_Sehaj_Bob") is None
    assert CC_RULE.match("a_b_c_d_e_f") is None


def test_date_field_requires_a_digit():
    # guards against coincidental matches on ordinary five-word names
    assert CC_RULE.match("some_random_five_token_name") is None


def test_literal_tokens_match_case_insensitively():
    rule = Rule(name="", pattern="{date}_CCM01_{patient_first}",
                replacements={"patient_first": "the patient"})
    assert rule.match("20Apr2026_ccm01_Sehaj") == {
        "date": "20Apr2026", "patient_first": "Sehaj",
    }
    assert rule.match("20Apr2026_intake_Sehaj") is None


def test_name_hints_first_matching_rule_wins(tmp_path):
    p = tmp_path / "rules.json"
    save_rules(
        [
            Rule(name="six tokens",
                 pattern="{date}_{date2}_{call_type}_{patient_first}_{pli}_{cc_first}",
                 replacements={"patient_first": "the patient", "cc_first": "CC"}),
            CC_RULE,
        ],
        p,
    )
    rules = load_rules(p)
    assert name_hints("calls/20Apr2026_ccm01_Sehaj_G_Bob.mp3", rules) == [
        ("Sehaj", "the patient"),
        ("Bob", "CC"),
    ]
    assert name_hints("01May2026_02May2026_ccm02_Liam_K_Dana.mp3", rules) == [
        ("Liam", "the patient"),
        ("Dana", "CC"),
    ]
    assert name_hints("notes.mp3", rules) == []


def test_no_rules_file_means_no_hints(tmp_path):
    assert load_rules(tmp_path / "missing.json") == []
    assert name_hints("20Apr2026_ccm01_Sehaj_G_Bob.mp3", []) == []


def test_load_tolerates_utf8_bom(tmp_path):
    # Notepad and Windows PowerShell write UTF-8 with a BOM
    p = tmp_path / "rules.json"
    body = save_rules([CC_RULE], tmp_path / "clean.json").read_text(encoding="utf-8")
    p.write_text(body, encoding="utf-8-sig")
    assert load_rules(p)[0].pattern == CC_RULE.pattern
