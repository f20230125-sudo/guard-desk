import json

import pytest

from guard.tools import advisories, manifests, versions
from guard.tools.codesearch import Workspace

# ---------- manifests ----------

PACKAGE_JSON = json.dumps({"dependencies": {"next": "16.3.8", "react": "^19.2.0"}, "devDependencies": {"eslint": "^9"}})
LOCK_V3 = json.dumps(
    {
        "lockfileVersion": 3,
        "packages": {
            "": {"dependencies": {"next": "16.3.8", "react": "^19.2.0"}, "devDependencies": {"eslint": "^9"}},
            "node_modules/next": {"version": "16.3.8"},
            "node_modules/react": {"version": "19.2.8"},
            "node_modules/eslint": {"version": "9.30.0", "dev": True},
            "node_modules/next/node_modules/postcss": {"version": "8.4.31"},
            "node_modules/@img/sharp": {"version": "0.34.1", "name": "@img/sharp"},
        },
    }
)


def test_package_lock_v3_marks_direct_and_dev():
    deps = manifests.parse_package_lock(LOCK_V3, "web/package-lock.json")
    by = {d.name: d for d in deps}
    assert by["next"].version == "16.3.8" and by["next"].direct and not by["next"].dev
    assert by["eslint"].dev
    assert not by["postcss"].direct  # nested: a dependency of next
    assert by["@img/sharp"].version == "0.34.1"


def test_merge_prefers_lockfile_and_keeps_declared_spec():
    deps = manifests.merge({"web/package.json": PACKAGE_JSON, "web/package-lock.json": LOCK_V3})
    react = next(d for d in deps if d.name == "react")
    assert react.version == "19.2.8" and react.spec == "^19.2.0" and react.direct


def test_requirements_and_pyproject():
    reqs = manifests.parse_requirements(
        "Flask==2.2.5\nrequests>=2.31  # http\n-e .\ngit+https://x\nJinja2 == 3.1.4 ; python_version>'3'\n",
        "requirements.txt",
    )
    by = {d.name: d for d in reqs}
    assert by["flask"].version == "2.2.5" and by["requests"].version is None and by["jinja2"].version == "3.1.4"
    py = manifests.parse_pyproject(
        '[project]\ndependencies=["httpx==0.28.1","pydantic>=2"]\n[project.optional-dependencies]\ndev=["pytest==8.3.0"]\n',
        "pyproject.toml",
    )
    by = {d.name: d for d in py}
    assert by["httpx"].version == "0.28.1" and by["pytest"].dev and by["pydantic"].version is None


def test_uv_lock_and_go_mod():
    lock = '[[package]]\nname = "Flask"\nversion = "3.0.0"\n[[package]]\nname = "me"\nversion = "0.1.0"\nsource = { editable = "." }\n'
    assert [(d.name, d.version) for d in manifests.parse_toml_lock(lock, "uv.lock")] == [("flask", "3.0.0")]
    gomod = "module x\n\ngo 1.22\n\nrequire (\n\tgithub.com/gin-gonic/gin v1.9.1\n\tgolang.org/x/net v0.17.0 // indirect\n)\nrequire github.com/a/b v0.1.0\n"
    deps = manifests.parse_go_mod(gomod, "go.mod")
    assert ("github.com/gin-gonic/gin", "1.9.1", True) in [(d.name, d.version, d.direct) for d in deps]
    assert ("golang.org/x/net", "0.17.0", False) in [(d.name, d.version, d.direct) for d in deps]
    assert any(d.name == "github.com/a/b" for d in deps)


def test_is_manifest_skips_vendored():
    assert manifests.is_manifest("web/package-lock.json")
    assert manifests.is_manifest("requirements-dev.txt")
    assert not manifests.is_manifest("web/node_modules/x/package.json")
    assert not manifests.is_manifest("tests/fixtures/package.json")


# ---------- versions ----------


def test_semver_ordering_with_prereleases():
    p = versions.SemVer.parse
    assert p("1.0.0-alpha") < p("1.0.0-alpha.1") < p("1.0.0-beta") < p("1.0.0")
    assert p("16.4.1") > p("16.3.8") and p("v2.0.0") == p("2.0.0")


NEXT_AFFECTED = {
    "package": {"ecosystem": "npm", "name": "next"},
    "ranges": [
        {
            "type": "SEMVER",
            "events": [{"introduced": "10.0.0"}, {"fixed": "15.5.28"}, {"introduced": "16.0.0"}, {"fixed": "16.4.1"}],
        }
    ],
}


def test_osv_range_two_branches():
    assert versions.in_osv_range("npm", "16.3.8", NEXT_AFFECTED)
    assert not versions.in_osv_range("npm", "16.4.1", NEXT_AFFECTED)
    assert versions.in_osv_range("npm", "15.5.27", NEXT_AFFECTED)
    assert not versions.in_osv_range("npm", "15.5.28", NEXT_AFFECTED)
    assert not versions.in_osv_range("npm", "9.9.9", NEXT_AFFECTED)


def test_last_affected_and_open_ranges():
    a = {"ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"last_affected": "2.2.5"}]}]}
    assert versions.in_osv_range("PyPI", "2.2.5", a) and not versions.in_osv_range("PyPI", "2.2.6", a)
    open_ = {"ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "1.0"}]}]}
    assert versions.in_osv_range("PyPI", "9.0", open_)


def test_choose_upgrade_smallest_safe_and_respects_major_rule():
    avail = ["16.3.8", "16.4.0", "16.4.1-canary.1", "16.4.1", "16.4.6", "17.0.0"]
    c = versions.choose_upgrade("npm", "16.3.8", avail, [NEXT_AFFECTED])
    assert (c.version, c.kind) == ("16.4.1", "minor")
    c2 = versions.choose_upgrade("npm", "16.3.8", avail, [NEXT_AFFECTED], exclude={"16.4.1"})
    assert c2.version == "16.4.6"
    blocked = {"ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "17.0.0"}]}]}
    c3 = versions.choose_upgrade("npm", "16.3.8", avail, [blocked], allow_major=False)
    assert c3.version is None and "major" in c3.reason


def test_bump_kind_zero_major():
    assert versions.bump_kind("npm", "0.3.1", "0.4.0") == "major"
    assert versions.bump_kind("PyPI", "2.2.5", "2.3.2") == "minor"
    assert versions.bump_kind("PyPI", "3.1.4", "3.1.6") == "patch"


# ---------- advisories ----------


@pytest.mark.parametrize(
    "vector,score",
    [
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", 9.8),
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:C/C:L/I:L/A:N", 6.1),
        ("CVSS:3.1/AV:L/AC:H/PR:H/UI:R/S:U/C:L/I:N/A:N", 1.8),
        ("CVSS:3.0/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N", 5.9),
        ("CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:C/C:H/I:H/A:H", 9.9),
    ],
)
def test_cvss3_matches_published_scores(vector, score):
    assert advisories.cvss3_base(vector) == score


def test_cvss_rejects_v4_and_labels():
    assert advisories.cvss3_base("CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N") is None
    assert advisories.label_for(9.8) == "critical" and advisories.label_for(6.1) == "moderate"


def _adv(id_, aliases):
    return advisories.Advisory(id_, aliases, "", "", "high", None, None, [], None, None, [], [])


def test_dedupe_prefers_ghsa():
    out = advisories.dedupe(
        [
            _adv("PYSEC-2023-62", ["CVE-2023-30861", "GHSA-m2qf-hxjv-5gpq"]),
            _adv("GHSA-m2qf-hxjv-5gpq", ["CVE-2023-30861"]),
        ]
    )
    assert [a.id for a in out] == ["GHSA-m2qf-hxjv-5gpq"]


# ---------- code search ----------


def test_workspace_grep_read_imports(tmp_path):
    (tmp_path / "web" / "src").mkdir(parents=True)
    (tmp_path / "web" / "next.config.ts").write_text("export default { images: { unoptimized: true } }\n")
    (tmp_path / "web" / "src" / "page.tsx").write_text(
        "import Image from 'next/image';\nexport default () => <Image src='/a.svg' />;\n"
    )
    (tmp_path / "app.py").write_text("import yaml\nfrom flask import Flask\n\napp = Flask(__name__)\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text("import Image from 'next/image'\n")
    ws = Workspace(tmp_path)
    assert "node_modules/x.js" not in ws.files()
    assert [h.cite() for h in ws.imports_of("npm", "next")] == ["web/src/page.tsx:1"]
    assert [h.cite() for h in ws.imports_of("PyPI", "pyyaml")] == ["app.py:1"]
    assert [h.cite() for h in ws.imports_of("PyPI", "flask")] == ["app.py:2"]
    assert ws.grep("unoptimized")[0].cite() == "web/next.config.ts:1"
    assert "web/next.config.ts" in ws.config_files()
    assert "    1  import yaml" in ws.read("app.py", 1, 2)
    with pytest.raises(FileNotFoundError):
        ws.read("../outside.txt")


def test_conflicting_sources_keep_the_stricter_reading(monkeypatch):
    osv = {
        "id": "GHSA-test-conf-lict",
        "aliases": ["CVE-2026-0001"],
        "summary": "s",
        "details": "d",
        "database_specific": {"severity": "MODERATE"},
        "affected": [
            {
                "package": {"ecosystem": "PyPI", "name": "demo"},
                "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "1.2.0"}]}],
            }
        ],
    }
    gh = {
        "severity": "critical",
        "cvss": {"score": 9.1},
        "cwes": [],
        "vulnerabilities": [{"package": {"name": "demo"}, "first_patched_version": "1.3.0"}],
    }
    monkeypatch.setattr(advisories, "osv_vuln", lambda i: osv)
    monkeypatch.setattr(advisories, "ghsa", lambda i: gh)
    a = advisories.load("GHSA-test-conf-lict")
    assert a.severity == "critical"
    assert any("Severity differs" in c for c in a.conflicts)
    assert any("1.2.0" in c and "1.3.0" in c for c in a.conflicts)


def test_empty_repository_is_a_quiet_skip(tmp_path, monkeypatch):
    import httpx

    from guard import cases, db
    from guard.config import reset_settings
    from guard.tools import github, http

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 't.sqlite').as_posix()}")
    reset_settings()
    db.reset_engine()
    db.init_db()
    http.set_client(httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(409))))
    try:
        with pytest.raises(github.EmptyRepository):
            github.head_sha("me/empty", "main")
        res = cases.SweepResult()
        cases.sweep_repo("me/empty", "main", res)
        assert res.checked == 1 and res.unchanged == 1 and not res.failed
    finally:
        http.set_client(None)
        db.reset_engine()
        reset_settings()


def test_who_uses_finds_the_framework_that_pulls_the_package_in(tmp_path, monkeypatch):
    from guard.agents import vera
    from guard.tools import registry

    (tmp_path / "requirements.txt").write_text("flask==2.0.0\nrequests==2.31.0\n")
    (tmp_path / "app.py").write_text("from flask import Flask\n\napp = Flask(__name__)\n")
    deps = {"flask": ["Werkzeug", "Jinja2"], "requests": ["urllib3", "idna"]}
    monkeypatch.setattr(registry, "requires", lambda eco, name: deps.get(name.lower(), []))
    ctx = vera.CaseContext("PyPI", "werkzeug", "2.0.0", None, Workspace(tmp_path), "me/app")
    tool = next(t for t in vera.tools_for(ctx) if t.name == "who_uses")
    out = json.loads(tool.invoke({}))
    assert [f["framework"] for f in out["pulled_in_by"]] == ["flask"]
    assert out["pulled_in_by"][0]["imported_at"][0]["cite"] == "app.py:1"


@pytest.mark.parametrize(
    "version,spec,ok",
    [
        ("19.2.8", "^18.2.0 || 19.0.0-rc-de68d2f4-20241204 || ^19.0.0", True),
        ("17.0.2", "^18.2.0 || ^19.0.0", False),
        ("1.4.3", "~1.4.0", True),
        ("1.5.0", "~1.4.0", False),
        ("0.3.9", "^0.3.1", True),
        ("0.4.0", "^0.3.1", False),
        ("2.1.0", ">=2.0.0 <3", True),
        ("3.0.0", ">=2.0.0 <3.0.0", False),
        ("1.9.9", "1.x", True),
        ("5.0.0", "*", True),
    ],
)
def test_npm_ranges(version, spec, ok):
    assert versions.npm_satisfies(version, spec) is ok


def test_priority_decision_follows_the_evidence():
    from guard import priority

    net_total = {"epss": 0.02, "data": {"cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}}
    local = {"epss": 0.01, "data": {"cvss_vector": "CVSS:3.1/AV:L/AC:L/PR:L/UI:R/S:U/C:L/I:N/A:N"}}
    kev = {
        "epss": 0.5,
        "data": {
            "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
            "kev": {"added": "2025-12-05", "cve": "CVE-1"},
        },
    }
    affected, clean, unchecked = {"verdict": {"status": "affected"}}, {"verdict": {"status": "not_affected"}}, {}
    assert priority.decide(affected, kev)["decision"] == "Act"
    assert priority.decide(unchecked, kev)["decision"] == "Attend"
    assert priority.decide(clean, kev)["decision"] == "Track"  # not running the code beats everything
    assert priority.decide(affected, net_total)["decision"] == "Track*"
    assert priority.decide(unchecked, net_total)["decision"] == "Track*"
    assert priority.decide(affected, local)["decision"] == "Track"
    assert (
        priority.decide(affected, {"epss": 0.3, "data": {}})["decision"] == "Track*"
    )  # likely exploited, vector unknown
    d = priority.decide(affected, kev)
    assert d["exploitation"] == "active" and d["automatable"] and d["impact"] == "total"
    assert any("known-exploited list since 2025-12-05" in w for w in d["why"])


def test_kev_marks_advisories(monkeypatch):
    from sqlalchemy import insert, select

    from guard import db, priority

    db.init_db()
    with db.tx() as conn:
        conn.execute(
            insert(db.advisories).values(id="GHSA-x", aliases=["CVE-2025-1"], summary="s", severity="high", data={})
        )
        conn.execute(
            insert(db.advisories).values(
                id="GHSA-y", aliases=["CVE-2025-2"], summary="s", severity="high", data={"kev": {"cve": "CVE-2025-2"}}
            )
        )
    monkeypatch.setattr(
        priority,
        "kev_catalog",
        lambda: {
            "version": "t",
            "count": 1,
            "entries": {"CVE-2025-1": {"added": "2025-01-01", "due": None, "ransomware": False, "name": "n"}},
        },
    )
    st = priority.refresh_kev()
    assert st["matched"] == ["GHSA-x"]
    with db.tx() as conn:
        data = {r[0]: r[1] for r in conn.execute(select(db.advisories.c.id, db.advisories.c.data))}
    assert (
        data["GHSA-x"]["kev"]["cve"] == "CVE-2025-1" and "kev" not in data["GHSA-y"]
    )  # one added, one that left the list
    assert priority.kev_status()["matched"] == 1


def test_adoption_names_a_brand_new_release(monkeypatch):
    from datetime import UTC, datetime, timedelta

    from guard.tools import http, registry

    now = datetime.now(UTC)
    info = registry.PackageInfo(
        "npm",
        "left-pad",
        ["1.0.0", "1.0.1"],
        released={"1.0.0": (now - timedelta(days=200)).isoformat(), "1.0.1": (now - timedelta(days=1)).isoformat()},
    )
    monkeypatch.setattr(http, "get_json", lambda *a, **k: {"downloads": {"1.0.0": 9990, "1.0.1": 10}})
    old = registry.adoption(info, "1.0.0")
    new = registry.adoption(info, "1.0.1")
    assert old["age_days"] >= 199 and old["share_of_weekly_downloads"] == 0.999 and "note" not in old
    assert new["age_days"] <= 1 and "last three days" in new["note"]


def test_reachability_follows_the_projects_own_imports():
    from guard.tools import reach

    files = {
        "app.py": "from flask import Flask\nfrom web.views import show\napp = Flask(__name__)\n@app.route('/')\ndef home():\n    return show()\n",
        "web/__init__.py": "",
        "web/views.py": "from .render import page\ndef show():\n    return page()\n",
        "web/render.py": "import yaml\ndef page():\n    return yaml.load(open('x'))\n",
        "scripts/migrate.py": "import yaml\nprint(yaml.safe_load('a: 1'))\n",
        "tests/test_render.py": "import yaml\n",
        "src/app/api/x/route.ts": "import { parse } from '@/lib/parse'\nexport async function GET() { return parse() }\n",
        "src/lib/parse.ts": "import YAML from 'yaml'\nexport function parse() { return YAML.parse('a') }\n",
    }
    out = reach.analyse(
        lambda p: files[p],
        list(files),
        ["web/render.py", "scripts/migrate.py", "tests/test_render.py", "src/lib/parse.ts"],
        ["yaml.load"],
    )
    users = {u["file"]: u for u in out["files_that_import_it"]}
    assert users["web/render.py"]["reachable"] and users["web/render.py"]["chain"] == [
        "app.py",
        "web/views.py",
        "web/render.py",
    ]
    assert not users["scripts/migrate.py"]["reachable"]
    assert not users["tests/test_render.py"]["reachable"] and "test" in users["tests/test_render.py"]["why"]
    assert users["src/lib/parse.ts"]["reachable"] and users["src/lib/parse.ts"]["chain"][0] == "src/app/api/x/route.ts"
    calls = out["calls_to_the_named_functions"]
    assert calls and calls[0]["cite"] == "web/render.py:3" and calls[0]["reachable"]


def test_github_api_calls_carry_the_token_and_other_hosts_never_do(monkeypatch):
    import httpx

    from guard.config import reset_settings
    from guard.tools import http

    monkeypatch.setenv("GITHUB_TOKEN", "tok-test")
    reset_settings()
    seen = []

    class Fake:
        def request(self, method, url, params=None, json=None, headers=None):
            seen.append((url, (headers or {}).get("Authorization")))
            return httpx.Response(200, json={}, request=httpx.Request(method, url))

    monkeypatch.setattr(http, "client", lambda: Fake())
    http.get_json("github", "https://api.github.com/advisories", log=False)
    http.get_json("osv", "https://api.osv.dev/v1/vulns/X", log=False)
    http.get_json("github_web", "https://github.com/a/b/commit/c.diff", log=False)
    assert seen[0] == ("https://api.github.com/advisories", "Bearer tok-test")
    assert seen[1][1] is None and seen[2][1] is None
    reset_settings()
