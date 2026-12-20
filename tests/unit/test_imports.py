from __future__ import annotations

from change_blindspot.models import ScanResult


def statuses(result: ScanResult) -> dict[str | None, tuple[str, str | None]]:
    return {i.specifier: (i.status.value, i.target or i.reason) for i in result.imports}


def test_every_status(scan):
    result = scan(
        {
            "package.json": '{"dependencies": {"react": "1", "@scope/kit": "1"}}',
            "src/a.ts": "import './b';\nimport './b.js';\nimport './style.css';\n"
            "import './data.json';\nimport '../dist/out';\nimport './secrets';\n"
            "import 'fs';\nimport 'node:path';\nimport 'react/jsx-runtime';\n"
            "import '@scope/kit/x';\nimport 'bun:test';\n"
            "import 'not-declared';\nimport './nope';\n",
            "src/b.ts": "",
            "src/style.css": "",
            "src/data.json": "{}",
            "dist/out.js": "",
            "src/secrets.ts": "",
        }
    )
    assert statuses(result) == {
        "./b": ("internal", "src/b.ts"),
        "./b.js": ("internal", "src/b.ts"),
        "./style.css": ("asset", "src/style.css"),
        "./data.json": ("asset", "src/data.json"),
        "../dist/out": ("excluded", "dist/out.js"),
        "./secrets": ("excluded", "src/secrets.ts"),
        "fs": ("external", None),
        "node:path": ("external", None),
        "react/jsx-runtime": ("external", None),
        "@scope/kit/x": ("external", None),
        "bun:test": ("external", None),
        "not-declared": ("unresolved", "module_not_found"),
        "./nope": ("unresolved", "file_not_found"),
    }


def test_each_package_uses_its_own_tsconfig(scan):
    config = '{"compilerOptions": {"paths": {"~/*": ["./src/*"]}}}'
    result = scan(
        {
            "web/tsconfig.json": config,
            "web/src/a.ts": "import '~/b';",
            "web/src/b.ts": "",
            "api/tsconfig.json": config,
            "api/src/a.ts": "import '~/b';",
            "api/src/b.ts": "",
        }
    )
    assert [i.target for i in result.imports] == ["api/src/b.ts", "web/src/b.ts"]


def test_solution_tsconfig_delegates_to_the_covering_reference(scan):
    result = scan(
        {
            "tsconfig.json": '{"files": [], "references": [{"path": "./tsconfig.app.json"}]}',
            "tsconfig.app.json": '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}, '
            '"include": ["src"]}',
            "src/a.ts": "import '@/b';",
            "src/b.ts": "",
        }
    )
    assert result.files[0].tsconfig == "tsconfig.app.json"
    assert result.imports[0].target == "src/b.ts"
    assert not result.warnings


def test_a_broken_tsconfig_is_a_warning(scan):
    result = scan({"tsconfig.json": '{"extends": "./gone"}', "a.ts": "import './b';", "b.ts": ""})
    assert [w.code for w in result.warnings] == ["tsconfig"]
    assert result.imports[0].target == "b.ts"
