"""The checks of a release: the addresses the plugin opens, what its texts promise, the pages left hidden.

The descriptors have the shape FilterMate Cloud serves at /.well-known/filtermate-agent; the addresses are asked to a
server of this computer, never to the ones they name.
"""
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_release_links as links  # noqa: E402
import check_release_promises as promises  # noqa: E402
import site_release_check  # noqa: E402

OPEN = {"trial_units": 20, "speech": True, "sales_open": True, "agent_texts": "0" * 16,
        "plans": [{"code": "essential", "name": "Essentiel", "monthly_eur_cents_ex_tax": 900, "units": 200,
                   "models": ["claude-haiku-5-5"]},
                  {"code": "pro", "name": "Pro", "monthly_eur_cents_ex_tax": 2900, "units": 1500,
                   "models": ["claude-haiku-5-5", "claude-sonnet-5-6"]}]}


def _tree(root, **files):
    """A release of 5.2.0 with every file the checks need, ``files`` (``__`` for ``/``) in place of the empty ones."""
    base = {"metadata.txt": "[general]\nversion=5.2.0\n", "README.md": "", "docs/releases/5.2.0.md": "",
            "website/cloud.html": "", "website/cloud.fr.html": "", "website/index.html": "",
            "website/index.fr.html": "", "filter_mate.py": "    UPGRADE_SERIES = '5.2'\n"}
    base.update(files)
    for name, content in base.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


def _found(tmp_path, descriptor, **files):
    return promises.promises(_tree(tmp_path, **files), descriptor)


@pytest.mark.parametrize("name, sentence, field", [
    ("README.md", "A new account comes with trial\n  credit, without a card.", "trial_units"),
    ("README.md", "Start with a 14-day trial.", "trial_units"),
    ("metadata.txt", "[general]\nversion=5.2.0\nabout=It offers a free trial.\n", "trial_units"),
    ("website/cloud.fr.html", "<p>Un nouveau compte reçoit un crédit d’essai, sans carte.</p>", "trial_units"),
    ("website/index.html", '<meta name="description" content="Trial credit without a card.">', "trial_units"),
    ("docs/releases/5.2.0.md", "- Dictation by the system, else by FilterMate Cloud after your yes.", "speech"),
    ("website/guide.fr.html", "<li>La dictée par FilterMate Cloud.</li>", "speech"),
])
def test_a_firm_promise_needs_the_service_to_confirm_it(tmp_path, name, sentence, field):
    assert _found(tmp_path, OPEN, **{name: sentence}) == []
    closed = dict(OPEN, **{field: 0 if field == "trial_units" else False})
    unknown = {key: value for key, value in OPEN.items() if key != field}
    for descriptor in (closed, unknown):
        found = _found(tmp_path, descriptor, **{name: sentence})
        assert len(found) == 1 and found[0].startswith(name + ":") and field in found[0], found


@pytest.mark.parametrize("sentence", [
    "When the service offers a trial, a new account starts with trial credit, without a card.",
    "Plans are monthly, with trial credit first when the service offers it.",
    "Quand le service offre un essai, un nouveau compte commence avec un crédit d’essai.",
    "Dictée : sinon par FilterMate Cloud après votre oui, quand le service le propose.",
    "Dictation by the system, else by FilterMate Cloud after your yes, when the service offers it.",
    "What is in the free trial?",
    "The trial uses Haiku and has no end date.",
    "Type or dictate a request: it needs a FilterMate Cloud account.",
    "Dictation reads a point cloud layer by its name.",
])
def test_a_sentence_that_promises_nothing_passes(tmp_path, sentence):
    assert _found(tmp_path, dict(OPEN, trial_units=0, speech=False), **{"README.md": sentence}) == []


CARDS = """<article><h3>Essentiel</h3><p>€{essential} <small>per month excl. VAT</small></p><ul><li>{small} AI usage units per month</li></ul></article>
<article><h3>Pro</h3><p>€29 <small>per month excl. VAT</small></p><ul><li>1,500 AI usage units per month</li></ul></article>
<p>Half-way through a period: about €10 excl. VAT, and 650 more units.</p>
<table><tr><th>A long task</th><td><span>1.5</span> units</td></tr><tr><th>Pro, 1,500 units</th><td>about 50 long tasks</td></tr></table>
<p>Essentiel (€9 a month excl. VAT, 200 units, Haiku) and Pro (€29 a month excl. VAT, 1,500 units).</p>"""
FRENCH = "<p>Essentiel à 9 € ou Pro à 29 € HT par mois.</p><p>Essentiel, 200 unités ; Pro, 1\u202f500 unités.</p>"


def test_prices_and_units_are_those_of_the_plan_they_are_said_of(tmp_path):
    pages = {"website/cloud.html": CARDS.format(essential=9, small=200), "website/cloud.fr.html": FRENCH}
    assert _found(tmp_path, OPEN, **pages) == []
    wrong = _found(tmp_path, OPEN, **{"website/cloud.html": CARDS.format(essential=29, small="1,500")})
    assert len(wrong) == 2 and all("Essentiel" in line for line in wrong), wrong
    assert "monthly" not in wrong[0] and "900 cents" in wrong[0] and "200 units" in wrong[1]
    # Without the plans nothing is confirmed.
    assert _found(tmp_path, dict(OPEN, plans=[]), **pages)


@pytest.mark.parametrize("sales", [False, None])
def test_a_price_is_a_sale_the_service_must_have_open(tmp_path, sales):
    descriptor = dict(OPEN, sales_open=sales)
    if sales is None:  # a service that does not say
        del descriptor["sales_open"]
    found = _found(tmp_path, descriptor, **{"website/cloud.fr.html": "<p>Pro à 29 € HT par mois.</p>"})
    assert len(found) == 1 and "sales_open" in found[0]
    assert _found(tmp_path, descriptor, **{"website/cloud.html": "<p>Once sales are open, Pro is €29 a month.</p>"}) == []
    for page, said in (("cloud.html", "<p>€29 <small>per month excl. VAT, once sales open</small></p>"),
                       ("cloud.fr.html", "<p>29 € <small>HT par mois, à l’ouverture des ventes</small></p>")):
        assert _found(tmp_path, descriptor, **{"website/" + page: "<h3>Pro</h3>" + said}) == []


def test_a_price_with_its_tax_explains_the_one_without(tmp_path):
    said = "<p>Pro : 29 € hors taxes par mois.</p><p>Avec une TVA de 20 % : 34,80 € toutes taxes comprises par mois.</p>"
    assert _found(tmp_path, OPEN, **{"website/cgv.fr.html": said}) == []
    assert len(_found(tmp_path, OPEN, **{"website/cgv.fr.html": said.replace("toutes taxes comprises", "")})) == 1
    # It is a sale all the same, and it hides no other price of its sentence.
    assert "sales_open" in _found(tmp_path, dict(OPEN, sales_open=False), **{"README.md": "Pro is €34.80 a month including tax."})[0]
    both = _found(tmp_path, OPEN, **{"website/cgv.fr.html": "", "README.md": "Pro: €35 per month excl. VAT, €42 incl. VAT."})
    assert len(both) == 1 and "says €35 for Pro" in both[0]


def test_the_pages_read_can_be_those_of_the_site_to_publish(tmp_path):
    root, site = _tree(tmp_path / "tree", **{"website/index.html": "<p>A free trial.</p>"}), tmp_path / "site"
    site.mkdir()
    for name in ("index.html", "index.fr.html", "cloud.html", "cloud.fr.html"):
        (site / name).write_text("", encoding="utf-8")
    descriptor = dict(OPEN, trial_units=0)
    assert len(promises.promises(root, descriptor)) == 1 and promises.promises(root, descriptor, site) == []
    (site / "cloud.html").unlink()
    with pytest.raises(ValueError, match="cloud.html"):
        promises.promises(root, descriptor, site)


def test_a_release_without_its_notes_is_not_checked(tmp_path, capsys):
    root = _tree(tmp_path)
    (root / "docs" / "releases" / "5.2.0.md").unlink()
    descriptor = tmp_path / "descriptor.json"
    descriptor.write_text(json.dumps(OPEN), encoding="utf-8")
    assert promises.main(["--root", str(root), "--descriptor", str(descriptor)]) == 1
    assert "docs/releases/5.2.0.md" in capsys.readouterr().out


@pytest.fixture
def server():
    """A server of this computer: ``asked`` what it got, ``absent`` the paths it answers 404, ``document`` the
    descriptor."""
    state = {"asked": [], "absent": set(), "document": OPEN}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            state["asked"].append(self.path)
            status = 404 if self.path in state["absent"] else 200
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(state["document"]).encode())

        def log_message(self, *args):
            pass

    held = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=held.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{held.server_address[1]}"
    yield state
    held.shutdown()
    held.server_close()


def test_the_descriptor_is_read_from_the_service(tmp_path, server, capsys):
    root = _tree(tmp_path, **{"README.md": "A free trial."})
    assert promises.main(["--root", str(root), "--url", server["url"]]) == 0
    server["document"] = dict(OPEN, trial_units=0)
    assert promises.main(["--root", str(root), "--url", server["url"] + "/"]) == 1
    assert server["asked"] == ["/.well-known/filtermate-agent"] * 2
    assert "trial_units: 0" in capsys.readouterr().out
    assert promises.main(["--root", str(root), "--url", "http://filtermate.invalid"]) == 1  # https only


def test_the_contact_form_the_pages_lead_to_must_answer(tmp_path, server, capsys):
    root = _tree(tmp_path, **{"website/cloud.html": '<a href="https://filtermate.cloud/contact?lang=en">Contact us</a>'})
    server["absent"] = {"/contact"}
    for url in (server["url"], server["url"] + promises.DISCOVERY):
        assert promises.main(["--root", str(root), "--url", url]) == 1
        assert "1 page(s) lead to https://filtermate.cloud/contact, which answers 404" in capsys.readouterr().out
    server["absent"] = set()
    assert promises.main(["--root", str(root), "--url", server["url"]]) == 0
    assert server["asked"] == [promises.DISCOVERY, "/contact"] * 3


def _cited(tmp_path):
    return _tree(tmp_path, **{
        "metadata.txt": "[general]\nversion=5.2.0\nhomepage=https://www.filtermate.cloud/\n",
        "README.md": "[guide](https://www.filtermate.cloud/guide.html#agent). See https://example.org/x.\n",
        "ui/a.py": 'URL = f"https://www.filtermate.cloud/{page}"\nOLD = "https://www.filtermate.cloud/old.html"\n',
        "standalone/install.sh": 'SOURCE="${X:-https://github.com/imagodata/filter_mate/archive/refs/tags/v5.2.0.zip}"\n',
        "docs/AI_AND_DATA.md": "<https://github.com/imagodata/filter_mate/issues>.\n",
        "docs/internal/notes.md": "https://www.filtermate.cloud/never-delivered.html\n"})


def test_the_addresses_cited_and_those_the_version_needs(tmp_path):
    found = links.addresses(_cited(tmp_path))
    repo, site = links.REPO, links.SITE
    assert found[f"{site}/guide.html"] == ["README.md:1", "needed by this version"]
    assert found[f"{site}/old.html"] == ["ui/a.py:2"]
    assert f"{repo}/issues" in found and f"{site}/upgrade-5.2.fr.html" in found
    assert f"{repo}/archive/refs/tags/v5.2.0.zip" in found
    assert f"{repo}/releases/download/v5.2.0/filter_mate_v5.2.0-cloud.zip" in found
    assert not [address for address in found if "{" in address or "never-delivered" in address or "example" in address]


def test_listing_asks_nothing_and_online_says_what_does_not_answer(tmp_path, server, capsys):
    root = _cited(tmp_path)
    assert links.main(["--root", str(root), "--via", server["url"]]) == 0 and server["asked"] == []
    assert links.main(["--root", str(root), "--online", "--via", server["url"]]) == 0
    assert "/www.filtermate.cloud/upgrade-5.2.html" in server["asked"]
    capsys.readouterr()
    server["absent"].add("/github.com/imagodata/filter_mate/archive/refs/tags/v5.2.0.zip")
    assert links.main(["--root", str(root), "--online", "--via", server["url"]]) == 1
    missing = [line for line in capsys.readouterr().out.splitlines() if line.startswith("MISSING")]
    assert len(missing) == 1 and "v5.2.0.zip" in missing[0] and "HTTP 404" in missing[0]
    with pytest.raises(SystemExit):
        links.main(["--root", str(root), "--online", "--via", "http://example.org"])


def test_an_invitation_is_asked_to_discord_itself(tmp_path, server, capsys):
    """The page of an invitation that is no longer valid answers 200: only the API says 404, or a date of end."""
    root = _tree(tmp_path, **{"README.md": "[Discord](https://discord.gg/Ab1-x), https://www.filtermate.cloud/guide.html"})
    arguments = ["--root", str(root), "--invitations", "--via", server["url"]]
    asked = "/discord.com/api/v10/invites/Ab1-x"
    server["document"] = {"code": "Ab1-x", "expires_at": None}
    assert links.main(arguments) == 0 and server["asked"] == [asked]  # nothing else is asked before the publication
    capsys.readouterr()
    server["document"] = {"code": "Ab1-x", "expires_at": "2027-01-06T10:00:00+00:00"}
    assert links.main(arguments) == 1
    assert "MISSING https://discord.gg/Ab1-x  <- README.md:1: expires on 2027-01-06" in capsys.readouterr().out
    server["absent"].add(asked)
    assert links.main(arguments) == 1 and "README.md:1: HTTP 404" in capsys.readouterr().out
    assert links.main(["--root", str(root), "--online", "--via", server["url"]]) == 1
    assert [line.split()[1] for line in capsys.readouterr().out.splitlines() if line.startswith("MISSING")] \
        == ["https://discord.gg/Ab1-x"]


def test_one_invitation_to_discord_everywhere():
    """The one the release checks: the site, which it does not read, says the same. A channel opens for members only."""
    read = links.sources(ROOT) + [ROOT / "config/config.json"] + sorted((ROOT / "website").glob("*.html"))
    said = {path: set(re.findall(r"https?://(?:www\.)?discord\.(?:gg|com)/[^\s\"'<>)]+", path.read_text(encoding="utf-8")))
            for path in read}
    found = {address for addresses in said.values() for address in addresses}
    assert len(found) == 1 and links.INVITATION.match(*found), {str(path): one for path, one in said.items() if one}
    assert {path.name for path in read if said[path]} >= {"filter_mate.py", "README.md", "config.default.json",
                                                          "config.yml", "index.html", "index.fr.html"}


def test_the_tree_of_today_names_its_upgrade_page():
    found = links.addresses(ROOT)
    assert f"{links.SITE}/upgrade-{links.upgrade_series(ROOT)}.html" in found
    assert f"{links.REPO}/blob/main/docs/AI_AND_DATA.md" in found
    assert not [address for address in found if re.search(r"[{}$]", address)]


def test_a_page_without_a_mark_is_not_left_hidden(tmp_path):
    noindex = '<meta name="robots" content="noindex">'
    pages = {"index.html": "<p>x</p>", "ready.html": "<p>x</p>", "forgotten.html": noindex,
             "draft.html": noindex + "<p data-draft>x</p>"}
    for name, content in pages.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    (tmp_path / "sitemap.xml").write_text("<loc>https://www.filtermate.cloud/</loc>"
                                          "<loc>https://www.filtermate.cloud/ready.html</loc>", encoding="utf-8")
    assert site_release_check.hidden(tmp_path) == [("forgotten.html", "still says noindex"),
                                                   ("forgotten.html", "is not in sitemap.xml")]


def test_no_ready_page_of_the_site_is_hidden():
    assert site_release_check.hidden() == []
