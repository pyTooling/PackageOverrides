[![Sourcecode on GitHub](https://img.shields.io/badge/pyTooling-PackageOverrides-63bf7f?longCache=true&style=flat-square&logo=GitHub)](https://GitHub.com/pyTooling/PackageOverrides)
[![License](https://img.shields.io/badge/license-Apache%202.0-97ca00?longCache=true&style=flat-square&logo=Apache)](LICENSE.md)
[![Latest tag](https://img.shields.io/github/v/tag/pyTooling/PackageOverrides?longCache=true&style=flat-square&logo=GitHub&label=latest%20tag)](https://GitHub.com/pyTooling/PackageOverrides/tags)
[![Last release](https://img.shields.io/github/release-date/pyTooling/PackageOverrides?longCache=true&style=flat-square&logo=GitHub&label=last%20release)](https://GitHub.com/pyTooling/PackageOverrides/releases/latest)
[![Pipeline](https://img.shields.io/github/actions/workflow/status/pyTooling/PackageOverrides/Pipeline.yml?branch=main&longCache=true&style=flat-square&label=pipeline&logo=GitHub%20Actions&logoColor=FFFFFF)](https://GitHub.com/pyTooling/PackageOverrides/actions/workflows/Pipeline.yml)

# PackageOverrides

Override package's URLs, licenses, etc. because the package's legal information on PyPI.org is misleading or wrong.

[`PackageOverrides.yaml`](PackageOverrides.yaml) states, per package, what a package index can't answer for: a license
the published metadata doesn't name unambiguously, the URL of the project's own LICENSE file, and a repository the
metadata doesn't point at. pyTooling reads it to render dependency tables with correct licenses.

> [!IMPORTANT]
> These statements are information compiled with care from the packages' metadata, LICENSE files and source files.
> They are no legal advice: check the licenses of what you distribute yourself.


## Usage

[pyTooling](https://github.com/pyTooling/pyTooling) (`pyTooling.Dependency.Python`) reads the file:

* `LicenseOverrides.FromSharedFile()` fetches the file attached to this repository's
  [latest release](https://github.com/pyTooling/PackageOverrides/releases/latest). If the fetch fails, it reads the
  copy pyTooling ships - this repository is a Git submodule of pyTooling.
* `LicenseOverrides.Combine()` combines it with a repository's own override file, which states only the packages
  specific to that repository.

The file's structure is described by pyTooling's JSON schema
[PackageOverrides v0.2](https://pyTooling.GitHub.io/pyTooling/Schemas/PackageOverrides-v0.2.html).


## What a statement covers

| Field           | Says                                                                                   | Covers                        |
| --------------- | -------------------------------------------------------------------------------------- | ----------------------------- |
| `license`       | The SPDX license expression of the package.                                            | Exactly the verified releases |
| `justification` | Why it is stated by hand.                                                              | The entry it belongs to       |
| `finding`       | A caveat a reader of the license should see, e.g. a text deviating from what it names. | The entry it belongs to       |
| `licenseURL`    | The project's own LICENSE file.                                                        | Every release (bare name)     |
| `repository`    | The project's repository, if the metadata doesn't point at it.                         | Every release (bare name)     |

A `license` key states exactly the releases [`tools/VerifyPackageOverrides.py`](tools/VerifyPackageOverrides.py)
verified:

* the releases in use during the five years before `analysedAt` - uploaded in them, or the last one before,
* each with the same LICENSE text (copyright lines aside) and the same license declarations in its source files as
  the newest one,
* the statement names every license declared in the source files,
* pyTooling parses the statement - every identifier is one `pyTooling.Licensing` knows, else every consumer rejects
  it, and
* a statement naming one SPDX license matches that license's
  [SPDX matching template](https://github.com/spdx/license-list-XML). A `LicenseRef-` names a text SPDX doesn't list:
  SPDX publishes no template for it, its justification defines it, and a human reads it.

A key is written `"<package> >=<oldest>, <=<newest>"`. A release that can't be verified - it ships no license file -
splits the range into two keys. A newer release isn't covered until the file is verified again, so a build warns for
it: nothing is stated for a release nobody checked.


## Text format

`justification` and `finding` are written in Markdown, restricted to a subset:

* paragraphs - a blank line starts a paragraph, a single line break is a space,
* hard line breaks - a backslash `\` at the end of the line (Markdown's two trailing spaces are removed by editors, see
  `.editorconfig`),
* unordered lists, where a text enumerates several items, like vendored components with their licenses,
* ordered lists, where the order matters, like the clauses of a license,
* block quotes, for license text cited from a file,
* inline code, italic, bold and links.

Headings, code blocks, tables, raw HTML, images, escapes and thematic breaks aren't part of it:
[`tools/VerifyPackageOverrides.py`](tools/VerifyPackageOverrides.py) reports each with the entry's key.

Inline code marks identifiers: SPDX identifiers and expressions (`BSD-3-Clause`), classifier values (`BSD License`),
metadata fields and their values (`license: BSD`), file names and paths (`LICENSE.txt`, `mypyc/lib-rt/getargs.c`) and
package names (`colorama`). License wording quoted from a file stays in quotation marks inside a sentence; a longer citation is a block quote. A text is written in full
sentences, a paragraph per topic.

Each text is a YAML literal block scalar `|-`, wrapped at 140 columns:

```yaml
  "colorama >=0.4.4, <=0.4.6":
    license:       BSD-3-Clause
    justification: |-
      Package `colorama` specifies only the classifier `BSD License`, which names `BSD-2-Clause`, `BSD-3-Clause` and
      `BSD-4-Clause` at once.

      0.4.4 and 0.4.5 add a free-text `license: BSD`, which is no less ambiguous.
```


## Releases

The statements are released as a collection, named by the release date as a calendar version `YYYY.MM.DD` -
`2026.12.06` is the release of 6 December 2026, one release per day at most.

* A release pull-request from `dev` to `main` is titled `vYYYY.MM.DD` and sets `release` in `PackageOverrides.yaml`
  to `YYYY.MM.DD`; the pipeline fails a release whose `release` differs (`tools/CheckReleaseVersion.py`).
* Merged, the pipeline tags it and publishes the release page with `PackageOverrides.yaml` attached - the file
  pyTooling fetches.
* `format` is the structure of the file (pyTooling's schema), unrelated to the release.


## Verifying

```bash
python -m pip install -r requirements.txt
python tools/VerifyPackageOverrides.py PackageOverrides.yaml
python tools/VerifyPackageOverrides.py --offline PackageOverrides.yaml   # texts and statement syntax only, no PyPI
```

Besides the statements, the tool checks the **coverage** of every package the file names, release by release over the
five years: a release's license is the statement covering it, else what the index publishes.

| Finding                                                                             | Result           |
| ----------------------------------------------------------------------------------- | ---------------- |
| A vendored license file (below the archive's top level) whose license isn't named   | failure          |
| The same in a release without a license file of its own (no statement can cover it) | critical warning |
| A release neither a statement covers nor the index resolves                         | warning          |
| A vendored license file no SPDX template identifies                                 | warning          |
| A component in a wheel's vendor directory without a license file of its own         | warning          |
| A LICENSE file not matching the template of the single license the index resolves   | warning          |

Exit code 0: every statement is verified and every vendored license named; warnings are for a human to read. The
pipeline runs it on every push and every Sunday, when covered packages may have published new releases. Downloaded
archives are cached between runs - a release's files never change on PyPI.


## Contributing

* One issue per package: what the package index publishes, and why that is wrong or ambiguous.
* One pull-request per package, solving that issue: the entry with its `justification` (and a `finding`, if a reader
  should see a caveat), verified by the tool.


## License

This repository is licensed under the [Apache License 2.0](LICENSE.md).

SPDX-License-Identifier: Apache-2.0
