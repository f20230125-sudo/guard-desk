"""Java (Maven, Gradle) and Go support: manifests, Maven versions, imports and reachability."""

import json

from guard.tools import manifests, reach
from guard.tools.codesearch import Workspace, java_packages
from guard.tools.versions import MavenVersion, in_osv_range, parse

POM = """<?xml version="1.0"?>
<!DOCTYPE project [<!ENTITY x "boom">]>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <groupId>com.example</groupId>
  <artifactId>shop</artifactId>
  <version>1.4.0</version>
  <properties>
    <jackson.version>2.13.2</jackson.version>
    <snake>${snake.base}.1</snake>
    <snake.base>1.30</snake.base>
  </properties>
  <dependencyManagement>
    <dependencies>
      <dependency><groupId>org.apache.commons</groupId><artifactId>commons-text</artifactId><version>1.9</version></dependency>
    </dependencies>
  </dependencyManagement>
  <dependencies>
    <dependency><groupId>com.fasterxml.jackson.core</groupId><artifactId>jackson-databind</artifactId><version>${jackson.version}</version></dependency>
    <dependency><groupId>org.yaml</groupId><artifactId>snakeyaml</artifactId><version>${snake}</version></dependency>
    <dependency><groupId>org.apache.commons</groupId><artifactId>commons-text</artifactId></dependency>
    <dependency><groupId>junit</groupId><artifactId>junit</artifactId><version>4.13</version><scope>test</scope></dependency>
    <dependency><groupId>com.example</groupId><artifactId>core</artifactId><version>${project.version}</version></dependency>
    <dependency><groupId>org.x</groupId><artifactId>ranged</artifactId><version>[1.0,2.0)</version></dependency>
  </dependencies>
</project>
"""


def test_pom_properties_managed_versions_and_scopes():
    deps = {d.name: d for d in manifests.parse_pom(POM, "pom.xml")}
    assert deps["com.fasterxml.jackson.core:jackson-databind"].version == "2.13.2"
    assert deps["org.yaml:snakeyaml"].version == "1.30.1"  # a property that refers to a property
    assert deps["org.apache.commons:commons-text"].version == "1.9"  # from dependencyManagement
    assert deps["junit:junit"].dev is True
    assert deps["com.example:core"].version == "1.4.0"
    assert deps["org.x:ranged"].version is None and deps["org.x:ranged"].spec == "[1.0,2.0)"


def test_child_poms_inherit_the_root_poms_properties():
    child = """<project><parent><groupId>com.example</groupId><artifactId>shop</artifactId><version>1.4.0</version></parent>
      <artifactId>web</artifactId>
      <dependencies>
        <dependency><groupId>com.fasterxml.jackson.core</groupId><artifactId>jackson-databind</artifactId><version>${jackson.version}</version></dependency>
        <dependency><groupId>org.apache.commons</groupId><artifactId>commons-text</artifactId></dependency>
      </dependencies></project>"""
    deps = manifests.merge({"pom.xml": POM, "web/pom.xml": child})
    web = {d.name: d.version for d in deps if d.manifest == "web/pom.xml"}
    assert web["com.fasterxml.jackson.core:jackson-databind"] == "2.13.2"
    assert web["org.apache.commons:commons-text"] == "1.9"
    assert manifests.is_manifest("web/pom.xml") and manifests.is_manifest("build.gradle.kts")


def test_gradle_and_version_catalog():
    gradle = """
ext.jacksonVersion = '2.12.1'
dependencies {
    implementation 'org.yaml:snakeyaml:1.29'
    implementation "com.fasterxml.jackson.core:jackson-databind:$jacksonVersion"
    implementation group: 'commons-io', name: 'commons-io', version: '2.6'
    testImplementation 'junit:junit:4.12'
    implementation 'io.netty:netty-all:4.1.+'
}
"""
    deps = {d.name: d for d in manifests.parse_gradle(gradle, "build.gradle")}
    assert deps["org.yaml:snakeyaml"].version == "1.29"
    assert deps["com.fasterxml.jackson.core:jackson-databind"].version == "2.12.1"
    assert deps["commons-io:commons-io"].version == "2.6"
    assert deps["junit:junit"].dev is True
    assert deps["io.netty:netty-all"].version is None  # a dynamic version is a range, not a pin
    toml = """
[versions]
jackson = "2.14.0"
[libraries]
jackson-databind = { module = "com.fasterxml.jackson.core:jackson-databind", version.ref = "jackson" }
guava = "com.google.guava:guava:31.1-jre"
"""
    cat = {d.name: d.version for d in manifests.parse_version_catalog(toml, "gradle/libs.versions.toml")}
    assert cat == {"com.fasterxml.jackson.core:jackson-databind": "2.14.0", "com.google.guava:guava": "31.1-jre"}


def test_maven_version_order():
    order = ["1.0-alpha1", "1.0-beta2", "1.0-M1", "1.0-rc1", "1.0-SNAPSHOT", "1.0", "1.0-sp1", "1.0.1", "1.1"]
    vs = [MavenVersion.parse(x) for x in order]
    assert vs == sorted(vs)
    assert MavenVersion.parse("5.3.20.RELEASE") == MavenVersion.parse("5.3.20")
    assert MavenVersion.parse("2.13.4.2") > MavenVersion.parse("2.13.4")
    assert MavenVersion.parse("1.0.0") == MavenVersion.parse("1")
    assert parse("Maven", "31.1-jre") > parse("Maven", "30.0-jre")
    affected = {"ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "2.0.0"}, {"fixed": "2.13.4.1"}]}]}
    assert in_osv_range("Maven", "2.13.4", affected)
    assert not in_osv_range("Maven", "2.13.4.2", affected)
    assert not in_osv_range("Maven", "1.9.13", affected)


def test_java_packages_for_maven_artifacts():
    assert java_packages("com.fasterxml.jackson.core:jackson-databind") == ["com.fasterxml.jackson.databind"]
    assert "org.apache.zookeeper" in java_packages("org.apache.zookeeper:zookeeper")
    assert "io.netty" in java_packages("io.netty:netty-codec-http")


def _files(root, files: dict[str, str]):
    for path, text in files.items():
        f = root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    return Workspace(root, "t")


JAVA = {
    "pom.xml": POM,
    "src/main/java/com/example/App.java": "package com.example;\n@SpringBootApplication\npublic class App {\n"
    "  public static void main(String[] a) { new OrderController(); }\n}\n",
    "src/main/java/com/example/OrderController.java": "package com.example;\nimport com.example.json.Codec;\n"
    "@RestController\npublic class OrderController { Codec c; }\n",
    "src/main/java/com/example/json/Codec.java": "package com.example.json;\n"
    "import com.fasterxml.jackson.databind.ObjectMapper;\npublic class Codec {\n"
    "  Object read(String s) throws Exception { return new ObjectMapper().readValue(s, Object.class); }\n}\n",
    "src/main/java/com/example/legacy/Old.java": "package com.example.legacy;\n"
    "import com.fasterxml.jackson.databind.ObjectMapper;\npublic class Old { ObjectMapper m; }\n",
    "src/test/java/com/example/CodecTest.java": "package com.example;\n"
    "import com.fasterxml.jackson.databind.ObjectMapper;\nclass CodecTest {}\n",
}


def test_java_imports_and_reachability(tmp_path):
    ws = _files(tmp_path, JAVA)
    users = [h.path for h in ws.imports_of("Maven", "com.fasterxml.jackson.core:jackson-databind")]
    assert set(users) == {
        "src/main/java/com/example/json/Codec.java",
        "src/main/java/com/example/legacy/Old.java",
        "src/test/java/com/example/CodecTest.java",
    }
    out = reach.analyse(lambda p: (tmp_path / p).read_text(), ws.files(), users, ["ObjectMapper.readValue"])
    by = {u["file"]: u for u in out["files_that_import_it"]}
    assert by["src/main/java/com/example/json/Codec.java"]["reachable"] is True
    # the controller is an entry point itself (it serves web requests), so the chain starts there
    assert by["src/main/java/com/example/json/Codec.java"]["chain"] == [
        "src/main/java/com/example/OrderController.java",
        "src/main/java/com/example/json/Codec.java",
    ]
    assert by["src/main/java/com/example/legacy/Old.java"]["reachable"] is False
    assert by["src/test/java/com/example/CodecTest.java"]["why"] == "test, example or tooling code"
    calls = out["calls_to_the_named_functions"]
    assert calls and calls[0]["cite"].startswith("src/main/java/com/example/json/Codec.java:") and calls[0]["reachable"]


GO = {
    "go.mod": "module github.com/acme/shop\n\ngo 1.21\n\nrequire (\n\tgolang.org/x/net v0.7.0\n)\n",
    "cmd/shop/main.go": 'package main\n\nimport (\n\t"github.com/acme/shop/internal/web"\n)\n\nfunc main() { web.Serve() }\n',
    "internal/web/server.go": 'package web\n\nimport "net/http"\n\nfunc Serve() { http.ListenAndServe(":8080", nil) }\n',
    "internal/web/html.go": 'package web\n\nimport (\n\th "golang.org/x/net/html"\n)\n\nfunc Clean(s string) { h.Parse(nil) }\n',
    "tools/gen/gen.go": 'package gen\n\nimport "golang.org/x/net/html"\n\nfunc Gen() { html.Parse(nil) }\n',
    "internal/web/html_test.go": 'package web\n\nimport "golang.org/x/net/html"\n',
}


def test_go_reachability(tmp_path):
    ws = _files(tmp_path, GO)
    users = [h.path for h in ws.imports_of("Go", "golang.org/x/net")]
    assert set(users) == {"internal/web/html.go", "tools/gen/gen.go", "internal/web/html_test.go"}
    out = reach.analyse(lambda p: (tmp_path / p).read_text(), ws.files(), users, ["html.Parse"])
    by = {u["file"]: u for u in out["files_that_import_it"]}
    # html.go is in the same package as server.go, which main imports
    assert by["internal/web/html.go"]["reachable"] is True
    assert by["internal/web/html.go"]["chain"][0] == "cmd/shop/main.go"
    assert by["tools/gen/gen.go"]["reachable"] is False
    assert by["internal/web/html_test.go"]["reachable"] is False
    assert "cmd/shop/main.go" in out["entry_points"]


def test_versions_kept_in_a_bom_module_are_found():
    bom = """<project><artifactId>deps-bom</artifactId><properties><protobuf.version>3.25.5</protobuf.version></properties>
      <dependencyManagement><dependencies><dependency><groupId>com.google.protobuf</groupId>
      <artifactId>protobuf-java</artifactId><version>${protobuf.version}</version></dependency></dependencies>
      </dependencyManagement></project>"""
    module = """<project><artifactId>rpc</artifactId><dependencies><dependency><groupId>com.google.protobuf</groupId>
      <artifactId>protobuf-java</artifactId></dependency></dependencies></project>"""
    root = "<project><groupId>org.x</groupId><artifactId>root</artifactId><version>1.0</version></project>"
    deps = manifests.merge({"pom.xml": root, "bom/pom.xml": bom, "rpc/pom.xml": module})
    rpc = {d.name: d.version for d in deps if d.manifest == "rpc/pom.xml"}
    assert rpc["com.google.protobuf:protobuf-java"] == "3.25.5"


def test_a_library_is_not_called_unreachable(tmp_path):
    files = {f"src/main/java/org/lib/C{i}.java": f"package org.lib;\npublic class C{i} {{}}\n" for i in range(200)}
    files["src/main/java/org/lib/Json.java"] = (
        "package org.lib;\nimport com.fasterxml.jackson.databind.ObjectMapper;\npublic class Json { ObjectMapper m; }\n"
    )
    ws = _files(tmp_path, files)
    users = [h.path for h in ws.imports_of("Maven", "com.fasterxml.jackson.core:jackson-databind")]
    out = reach.analyse(lambda p: (tmp_path / p).read_text(), ws.files(), users, [])
    assert out["looks_like_a_library"] is True
    assert out["files_that_import_it"][0]["reachable"] is None
    assert "library" in out["files_that_import_it"][0]["why"]


def test_a_go_package_inside_a_module_resolves_to_the_module(tmp_path):
    from guard.agents import vera
    from guard.tools.advisories import Advisory

    ws = _files(tmp_path, {"go.mod": GO["go.mod"]})
    adv = Advisory(
        "GO-2024-3333",
        [],
        "html parse",
        "",
        "high",
        7.5,
        None,
        [],
        None,
        None,
        [],
        affected=[{"package": {"ecosystem": "Go", "name": "golang.org/x/net/html"}}],
    )
    assert vera.guess_package(adv, ws) == ("Go", "golang.org/x/net", "0.7.0")


def test_of_several_installed_versions_the_vulnerable_one_is_reported(tmp_path):
    from guard.agents import vera
    from guard.tools.advisories import Advisory

    def pom(v):
        return (
            "<project><artifactId>m</artifactId><dependencies><dependency><groupId>org.hibernate</groupId>"
            f"<artifactId>hibernate-core</artifactId><version>{v}</version></dependency></dependencies></project>"
        )

    ws = _files(tmp_path, {"a/pom.xml": pom("5.6.2.Final"), "b/pom.xml": pom("5.2.18.Final")})
    adv = Advisory(
        "GHSA-x",
        [],
        "sql",
        "",
        "high",
        7.4,
        None,
        [],
        None,
        None,
        [],
        affected=[
            {
                "package": {"ecosystem": "Maven", "name": "org.hibernate:hibernate-core"},
                "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"last_affected": "5.4.23.Final"}]}],
            }
        ],
    )
    assert vera.guess_package(adv, ws) == ("Maven", "org.hibernate:hibernate-core", "5.2.18.Final")


def test_an_imported_bom_sets_its_groups_versions():
    pom = """<project><artifactId>app</artifactId>
      <properties><netty.version>4.1.94.Final</netty.version></properties>
      <dependencyManagement><dependencies>
        <dependency><groupId>io.netty</groupId><artifactId>netty-bom</artifactId><version>${netty.version}</version>
          <type>pom</type><scope>import</scope></dependency>
        <dependency><groupId>com.fasterxml.jackson</groupId><artifactId>jackson-bom</artifactId><version>2.15.2</version>
          <type>pom</type><scope>import</scope></dependency>
      </dependencies></dependencyManagement>
      <dependencies>
        <dependency><groupId>io.netty</groupId><artifactId>netty-handler</artifactId></dependency>
        <dependency><groupId>com.fasterxml.jackson.core</groupId><artifactId>jackson-databind</artifactId></dependency>
        <dependency><groupId>org.other</groupId><artifactId>thing</artifactId></dependency>
      </dependencies></project>"""
    deps = {d.name: d.version for d in manifests.parse_pom(pom, "pom.xml")}
    assert deps["io.netty:netty-handler"] == "4.1.94.Final"
    assert deps["com.fasterxml.jackson.core:jackson-databind"] == "2.15.2"
    assert deps["org.other:thing"] is None
    assert not any(k.endswith(":*") for k in deps)


def test_java_packages_that_differ_from_the_group():
    assert java_packages("com.graphql-java:graphql-java") == ["graphql"]
    assert java_packages("at.yawk.lz4:lz4-java") == ["net.jpountz"]


GOVULN_OUT = "\n".join(
    json.dumps(o)
    for o in [
        {"config": {"scanner_name": "govulncheck"}},
        {"osv": {"id": "GO-2020-0017", "aliases": ["CVE-2020-26160", "GHSA-w73w-5m7g-f7qc"]}},
        {"osv": {"id": "GO-2026-6603", "aliases": ["CVE-2026-1"]}},
        {"finding": {"osv": "GO-2020-0017", "trace": [{"module": "github.com/dgrijalva/jwt-go"}]}},
        {
            "finding": {
                "osv": "GO-2020-0017",
                "trace": [{"module": "github.com/dgrijalva/jwt-go", "package": "github.com/dgrijalva/jwt-go"}],
            }
        },
        {
            "finding": {
                "osv": "GO-2026-6603",
                "trace": [
                    {
                        "module": "golang.org/x/net",
                        "package": "golang.org/x/net/http2",
                        "function": "Error",
                        "receiver": "GoAwayError",
                    },
                    {
                        "module": "github.com/labstack/echo/v4",
                        "package": "github.com/labstack/echo/v4",
                        "function": "DefaultHTTPErrorHandler",
                        "receiver": "*Echo",
                        "position": {"filename": "echo.go", "line": 372},
                    },
                ],
            }
        },
    ]
)


def test_govulncheck_levels():
    import json as _json  # noqa: F401

    from guard.tools import govuln

    objs = govuln._parse(GOVULN_OUT)
    result = {
        "ok": True,
        "osv": {o["osv"]["id"]: o["osv"]["aliases"] for o in objs if "osv" in o},
        "findings": [o["finding"] for o in objs if "finding" in o],
    }
    imported = govuln.verdict_for(result, {"CVE-2020-26160"}, "github.com/labstack/echo/v4")
    assert imported["level"] == "imported" and imported["go_ids"] == ["GO-2020-0017"]
    called = govuln.verdict_for(result, {"CVE-2026-1"}, "github.com/labstack/echo/v4")
    assert called["level"] == "called"
    assert called["call_paths"][0]["called_from"] == [
        {"function": "*Echo.DefaultHTTPErrorHandler", "cite": "echo.go:372"}
    ]
    assert govuln.verdict_for(result, {"CVE-1999-0001"}, None)["level"] == "none"
    assert govuln.verdict_for({"ok": False, "error": "no go"}, {"x"})["available"] is False
