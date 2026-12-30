"""The site to publish: the blanks filled from one sheet, the drafts that wait left out, and nothing that leads to them.

It builds from website/ as it is, with values made up here.
"""
import configparser
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_release_site as tool  # noqa: E402
import check_release_promises as promises  # noqa: E402
import site_release_check  # noqa: E402

GIVEN = {"publisher": {"name": "Exemple & Fils", "legal_form_fr": "SAS au capital de 1 000 €", "legal_form_en": "SAS, capital €1,000",
                       "address": "1 rue de l’Exemple, 69000 Lyon", "phone": "01 00 00 00 00", "registration_fr": "SIREN 000 000 000",
                       "registration_en": "SIREN 000 000 000", "vat": "FR00000000000", "director": "Prénom Nom",
                       "contact_email": "contact@example.org"},
         "host": {"phone": "+357 00", "country_fr": "en France", "country_en": "France"},
         "durations": {"host_backups_days": "14"}, "reviewed": {"legal": "2027-01-01"}}
OPEN = {"site": {"sales": "open", "leave_out": "teams"}, "reviewed": {"terms": "2027-02-10"},
        "terms": {"mediator_name": "Médiateur Exemple", "mediator_address": "2 rue X, 75000 Paris"}}
LEGAL = tool.DRAFTS["legal"]


def _sheet(folder, *layers):
    """The example of the repository, with ``layers`` ({section: {key: value}}) over it."""
    read = configparser.ConfigParser(interpolation=None)
    read.read(ROOT / "scripts" / "release_site.example.ini", encoding="utf-8")
    for layer in layers:
        read.read_dict(layer)
    path = folder / "sheet.ini"
    with open(path, "w", encoding="utf-8") as handle:
        read.write(handle)
    return path


def _built(folder, *layers):
    problems = tool.build(tool.Sheet(_sheet(folder, GIVEN, *layers)), folder / "site")
    return problems, lambda name: (folder / "site" / name).read_text(encoding="utf-8")


def _service(sales_open):
    return {"trial_units": 0, "speech": False, "sales_open": sales_open,
            "plans": [{"name": "Essentiel", "monthly_eur_cents_ex_tax": 900, "units": 300},
                      {"name": "Pro", "monthly_eur_cents_ex_tax": 2900, "units": 1500}]}


def test_the_example_says_what_is_missing_and_for_which_pages(tmp_path, capsys):
    assert tool.main(["--values", str(_sheet(tmp_path)), "--out", str(tmp_path / "site")]) == 1
    said = capsys.readouterr().out
    assert "publisher.name, for " + ", ".join(LEGAL) in said and "reviewed.legal" in said and "cannot be published" in said
    # What is asked is what only the publisher knows: no clause of a lawyer, no duration of the service.
    asked = set(re.findall(r"NOT READY: (\w+)\.", said))
    assert asked == {"publisher", "host", "durations", "reviewed"}
    assert re.findall(r"durations\.(\w+)", said) == ["host_backups_days"]


def test_a_site_without_its_drafts_leads_nowhere_to_them(tmp_path):
    problems, page = _built(tmp_path)
    assert problems == [] and site_release_check.pending(tmp_path / "site") == [] == site_release_check.hidden(tmp_path / "site")
    for name in tool.TERMS + ("teams.html", "equipes.fr.html"):
        assert not (tmp_path / "site" / name).exists()
        assert not [path.name for path in (tmp_path / "site").glob("*.html") if name in path.read_text(encoding="utf-8")], name
    assert "data-only" not in page("cloud.html") + page("cloud.fr.html")
    assert "à l’ouverture des ventes" in page("cloud.fr.html") and "once sales open" in page("cloud.html")
    # Every page, whatever its language, leads to the legal notice and to the privacy policy.
    for path in (tmp_path / "site").glob("*.html"):
        source = path.read_text(encoding="utf-8")
        notice, privacy = ("mentions-legales.fr.html", "confidentialite.fr.html") if '<html lang="fr"' in source else (
            "legal-notice.html", "privacy.html")
        if "<footer" in source:
            assert source.split("<footer")[-1].count(f'href="{notice}"') >= 1 <= source.split("<footer")[-1].count(f'href="{privacy}"'), path.name


def test_the_blanks_are_filled_in_both_languages(tmp_path):
    problems, page = _built(tmp_path)
    assert problems == []
    notice, french = page("legal-notice.html"), page("mentions-legales.fr.html")
    assert "Exemple &amp; Fils, SAS au capital de 1 000 €, 1 rue de l’Exemple" in french and "Exemple &amp; Fils, SAS, capital" in notice
    assert "Version du 1er janvier 2027." in french and "Version of 1 January 2027. It translates the <a" in notice
    assert "The French version prevails.</p>" in notice and '<a href="mailto:contact@example.org">' in french
    privacy = page("confidentialite.fr.html")
    assert "Décompte de vos appels : 400 jours. Périodes payées, offertes ou d’essai : 5 ans après" in privacy
    assert "au bout de 60 jours au plus, et celles de l’hébergeur au bout de 14 jours" in privacy
    # What the service does not offer has no paragraph left, not even an empty one.
    for name in LEGAL:
        assert "reCAPTCHA" not in page(name) and "noindex" not in page(name) and not re.search(r"<p>\s*</p>|\[", page(name).split("<main")[1].split("</main>")[0])


def test_sales_open_bring_the_terms_and_the_price_without_reserve(tmp_path):
    problems, page = _built(tmp_path, OPEN)
    assert problems == []
    assert "ouverture des ventes" not in page("cloud.fr.html") and "9 € <small>HT par mois</small>" in page("cloud.fr.html")
    terms = page("cgv.fr.html")
    assert "10,80 € et 34,80 € toutes taxes comprises" in terms and "Médiateur Exemple, 2 rue X" in terms and "{" not in terms.split("<main")[1].split("</main>")[0]
    assert "€10.80 and €34.80 per month including tax" in page("terms.html") and "Version of 10 February 2027" in page("terms.html")
    assert 'href="cgv.fr.html"' in page("cloud.fr.html")


@pytest.mark.parametrize("sales, layers", [(False, ()), (True, (OPEN,))])
def test_what_the_built_site_promises_is_what_the_service_offers(tmp_path, sales, layers):
    assert _built(tmp_path, *layers)[0] == []
    of_the_site = lambda descriptor: [line for line in promises.promises(ROOT, descriptor, tmp_path / "site") if "/site/" in line]
    assert of_the_site(_service(sales)) == []
    if sales:  # the same pages while the service still sells nothing
        assert len(of_the_site(_service(False))) >= 8


@pytest.mark.parametrize("layer, said", [
    ({"site": {"sales": "open"}}, "the terms of sale are left out"),
    ({"service": {"captcha": "yes"}}, "service.captcha_fr"),
    ({"reviewed": {"legal": ""}}, "reviewed.legal"),
    ({"site": {"leave_out": "terms"}}, "reviewed.teams"),
])
def test_a_site_that_is_not_ready_says_why(tmp_path, layer, said):
    problems, _ = _built(tmp_path, layer)
    assert any(said in problem for problem in problems), problems


@pytest.mark.parametrize("layer, said", [
    ({"durations": {"calls_days": "30"}}, "91 at least"), ({"reviewed": {"legal": "1 janvier"}}, "2027-01-31"),
    ({"site": {"leave_out": "cloud"}}, "legal, terms, teams"), ({"site": {"sales": "soon"}}, "open, closed")])
def test_a_value_the_service_or_the_tool_refuses_builds_nothing(tmp_path, capsys, layer, said):
    assert tool.main(["--values", str(_sheet(tmp_path, GIVEN, layer)), "--out", str(tmp_path / "site")]) == 1
    assert said in capsys.readouterr().out


def test_nothing_is_written_over(tmp_path, capsys):
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "mine.txt").write_text("x", encoding="utf-8")
    assert tool.main(["--values", str(_sheet(tmp_path, GIVEN)), "--out", str(tmp_path / "site")]) == 1
    assert "is not empty" in capsys.readouterr().out and len(list((tmp_path / "site").iterdir())) == 1


def test_the_settings_of_the_service_are_those_the_pages_say(tmp_path, capsys):
    assert tool.main(["--values", str(_sheet(tmp_path, GIVEN)), "--server-lines"]) == 0
    closed = capsys.readouterr().out
    assert "KEEP_CALLS_DAYS=400\n" in closed and "KEEP_UNCONFIRMED_DAYS=30\n" in closed and "TERMS" not in closed
    assert tool.main(["--values", str(_sheet(tmp_path, GIVEN, OPEN)), "--server-lines"]) == 0
    opened = capsys.readouterr().out
    for line in ("LEGAL_TERMS_URL=https://www.filtermate.cloud/cgv.fr.html", "TERMS_VERSION=2027-02-10", "WITHDRAWAL_DAYS=14",
                 "CHECKOUT_CONSENT=true", "DISPLAY_TAX_PERCENT=20"):
        assert line + "\n" in opened, line


def test_every_blank_of_the_pages_has_a_text(tmp_path):
    """A key misspelt in a page would only be seen on the day the site is published."""
    problems, _ = _built(tmp_path, OPEN, {"site": {"leave_out": ""}, "reviewed": {"teams": "2027-03-01"}})
    assert problems == []


@pytest.mark.skipif(not shutil.which("bash") or not shutil.which("git"), reason="needs bash and git")
def test_a_rehearsal_starts_on_a_commit_and_in_a_new_directory(tmp_path):
    script = "scripts/rehearse_release.sh"
    source = (ROOT / script).read_text(encoding="utf-8")
    commands = [line for line in source.splitlines() if not line.lstrip().startswith("#")]
    pushes = [line for line in commands if re.search(r"\bpush\b", line) and "echo" not in line]
    assert len(pushes) == 1 and "remote set-url --push origin no-push-in-a-rehearsal" in pushes[0], pushes
    tree = tmp_path / "tree"
    (tree / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / script, tree / script)
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    for folder, said in ((tmp_path, "name a new directory"), (tmp_path / "new", "left to commit")):
        done = subprocess.run(["bash", str(tree / script), str(folder)], capture_output=True, text=True, timeout=60)
        assert done.returncode == 2 and said in done.stdout, done
    assert not (tmp_path / "new").exists()
