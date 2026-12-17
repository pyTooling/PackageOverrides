# ======================================================================================================================================== #
#             _____           _ _               ____            _                     ___                      _     _                     #
#  _ __  _   |_   _|__   ___ | (_)_ __   __ _  |  _ \ __ _  ___| | ____ _  __ _  ___ / _ \__   _____ _ __ _ __(_) __| | ___  ___           #
# | '_ \| | | || |/ _ \ / _ \| | | '_ \ / _` | | |_) / _` |/ __| |/ / _` |/ _` |/ _ \ | | \ \ / / _ \ '__| '__| |/ _` |/ _ \/ __|          #
# | |_) | |_| || | (_) | (_) | | | | | | (_| |_|  __/ (_| | (__|   < (_| | (_| |  __/ |_| |\ V /  __/ |  | |  | | (_| |  __/\__ \          #
# | .__/ \__, ||_|\___/ \___/|_|_|_| |_|\__, (_)_|   \__,_|\___|_|\_\__,_|\__, |\___|\___/  \_/ \___|_|  |_|  |_|\__,_|\___||___/          #
# |_|    |___/                          |___/                             |___/                                                            #
# ======================================================================================================================================== #
# Authors:                                                                                                                                 #
#   Patrick Lehmann                                                                                                                        #
#                                                                                                                                          #
# License:                                                                                                                                 #
# ======================================================================================================================================== #
# Copyright 2026-2026 Patrick Lehmann - Boetzingen, Germany                                                                                #
#                                                                                                                                          #
# Licensed under the Apache License, Version 2.0 (the "License");                                                                          #
# you may not use this file except in compliance with the License.                                                                         #
# You may obtain a copy of the License at                                                                                                  #
#                                                                                                                                          #
#   http://www.apache.org/licenses/LICENSE-2.0                                                                                             #
#                                                                                                                                          #
# Unless required by applicable law or agreed to in writing, software                                                                      #
# distributed under the License is distributed on an "AS IS" BASIS,                                                                        #
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.                                                                 #
# See the License for the specific language governing permissions and                                                                      #
# limitations under the License.                                                                                                           #
#                                                                                                                                          #
# SPDX-License-Identifier: Apache-2.0                                                                                                      #
# ======================================================================================================================================== #
#
"""
Verify the license statements of a package override file, and its coverage, release by release.

For every package the file names, each final release in use during the window - uploaded in it, or the last one before
it - is read from PyPI:

* what the package index publishes, resolved in the order :class:`~pyTooling.Dependency.Python.LicenseOverrides`'
  consumer uses (``license_expression``, ``license``, a classifier meaning exactly one license),
* the LICENSE file of the release's sdist (else its wheel), normalized: copyright lines dropped, whitespace collapsed,
* the license declarations in the source files of the wheel (else the sdist), e.g. an ``SPDX-License-Identifier``
  or a license named in a module header - a file under another license than the LICENSE file names,
* the license files below the archive's top level - a vendored component's license, like ``vendor/llhttp/LICENSE`` -
  identified by the SPDX matching templates of the licenses pyTooling knows.

A statement is verified, if pyTooling parses it - an identifier pyTooling doesn't know makes every consumer reject the
statement -, every release its key covers has the same normalized LICENSE text and the same declarations as the newest
release it covers, and the statement names every license declared in the source files.
A statement naming one SPDX license is also matched against that license's SPDX matching template
(``spdx/license-list-XML``): the newest covered release's LICENSE text must match it to its end. A compound statement
(``A AND B``) and a ``LicenseRef-`` statement, which SPDX publishes no template for, are read by a human. Archives are
read in memory; nothing is extracted.

Coverage: a release's license is the statement covering it, else what the index publishes. A vendored license the
release's license doesn't name fails - a critical warning only for a release without a license file of its own, which no
statement can cover; a release neither the index nor a statement resolves - a build warns for it too -,
a vendored license file no template identifies, a component in a wheel's vendor directory (``_vendor/packaging``)
without a license file of its own, and a LICENSE file not matching the template of the single license the index
resolves are reported as warnings, for a human to read.

Texts: every ``justification`` and ``finding`` is Markdown restricted to a subset - paragraphs, unordered and ordered
lists, block quotes, inline code, italic, bold, links and hard line breaks. Any other construct, like a heading, a code
block or raw HTML, fails; the entry's key and the construct are reported. ``--offline`` checks only the texts and that pyTooling parses every statement, without
reading PyPI.

Exit code 0: every statement is verified, every vendored license named, every text in the subset. Exit code 1:
otherwise.

Usage::

   python tools/VerifyPackageOverrides.py PackageOverrides.yaml
   python tools/VerifyPackageOverrides.py --years 5 --cache .cache/overrides PackageOverrides.yaml
   python tools/VerifyPackageOverrides.py --offline PackageOverrides.yaml
"""
from argparse                    import ArgumentParser
from dataclasses                 import dataclass, field
from datetime                    import datetime, timedelta, timezone
from hashlib                     import sha256
from io                          import BytesIO
from pathlib                     import Path, PurePosixPath
from re                          import compile as re_compile, escape as re_escape, split as re_split, sub as re_sub, IGNORECASE, Pattern
from sys                         import exit as sys_exit
from tarfile                     import open as tarfile_open
from tempfile                    import gettempdir
from typing                      import Any, Iterable, Optional as Nullable
from xml.etree.ElementTree       import Element, fromstring as xml_fromstring
from zipfile                     import ZipFile

from markdown_it                 import MarkdownIt
from packaging.version           import InvalidVersion, Version
from requests                    import HTTPError, Session
from ruamel.yaml                 import YAML

from pyTooling.Common            import getFullyQualifiedName
from pyTooling.Dependency.Python import LicenseOverrides
from pyTooling.Licensing         import LicenseExpression, LicenseExpressionError, LICENSES_BY_CLASSIFIER, SPDX_INDEX
from pyTooling.Versioning        import SemanticVersion


LICENSE_FILE = re_compile(r"^(LICEN[CS]E|COPYING)(\.\w+)?$", IGNORECASE)
"""Name of a license file at an archive's top level or in a wheel's ``.dist-info``."""

VENDORED_LICENSE_FILE = re_compile(r"^(LICEN[CS]E|COPYING)([-._][\w.-]+)?$", IGNORECASE)
"""Name of a license file below an archive's top level, such as ``LICENSE-MIT`` - a vendored component's license."""

NOT_INSTALLED = frozenset(("tests", "test", "testing", "docs", "doc", "examples"))
"""Directories of an sdist that aren't installed: a license file there belongs to a test fixture or the documentation."""

VENDOR_DIRECTORIES = frozenset(("vendor", "vendored", "_vendor", "_vendored", "third_party", "_third_party"))
"""Directories holding vendored components, one sub-directory or module each."""

EXPRESSION_TOKEN = re_compile(r"[A-Za-z0-9.+-]+")
"""A license identifier in an SPDX expression; the operators ``AND``, ``OR`` and ``WITH`` are dropped by the caller."""

DECLARATIONS = {
	"SPDX":     re_compile(r"SPDX-License-Identifier:\s*\(?([^\s*#()]+)"),
	"0BSD":     re_compile(r"(?<!['\"])\b0BSD\b(?!['\"])|Zero[- ]Clause BSD|BSD Zero[- ]Clause", IGNORECASE),
	"Apache":   re_compile(r"Apache License,? Version", IGNORECASE),
	"GPL":      re_compile(r"GNU General Public License", IGNORECASE),
	"LGPL":     re_compile(r"GNU (Lesser|Library) General Public License", IGNORECASE),
	"MPL":      re_compile(r"Mozilla Public License", IGNORECASE),
	"PSF":      re_compile(r"Python Software Foundation License|PSF License", IGNORECASE),
	"ZPL":      re_compile(r"Zope Public License", IGNORECASE),
}
"""License declarations searched for in source files. A hit is reported by its key (``SPDX`` with the identifier)."""

STATED_AS = {
	"0BSD":     ("0BSD",),
	"Apache":   ("Apache-",),
	"GPL":      ("GPL-",),
	"LGPL":     ("LGPL-",),
	"MPL":      ("MPL-",),
	"PSF":      ("PSF-", "Python-"),
	"ZPL":      ("ZPL-",),
}
"""SPDX identifier prefixes a statement must name for a declaration found in the source files."""

SPDX_TEMPLATE_URL = "https://raw.githubusercontent.com/spdx/license-list-XML/main/src/{identifier}.xml"
"""Matching template of an SPDX license in the SPDX License List's XML sources."""

SPDX_NAMESPACE = "{http://www.spdx.org/license}"
"""XML namespace of the SPDX License List's sources."""

FSF_ADDRESS = re_compile(r"51\s+Franklin\s+Street,\s+Fifth\s+Floor,\s+Boston,\s+MA\s+02110-1301,?\s+USA")
"""The Free Software Foundation's address, as a template writes it literally."""

FSF_ADDRESS_PATTERN = ".{54,64}"
"""Any address in its place, the pattern of SPDX's ``freeSoftwareFoundationAddress`` alternative (GPL-2.0)."""

SINGLE_LICENSE = re_compile(r"^[A-Za-z0-9.+-]+$")
"""A statement naming one license, which has a matching template - unless it's a ``LicenseRef-``."""

LICENSE_REF = "LicenseRef-"
"""Prefix of a license SPDX doesn't list: defined by the statement's justification, SPDX publishes no template for it."""

SOURCE_SUFFIXES = (".py", ".pyi", ".js", ".css", ".sty", ".tex", ".c", ".h", ".cpp", ".pyx")
"""Files searched for license declarations."""

TEXT_FIELDS = ("justification", "finding")
"""Fields of an entry holding a text in Markdown, restricted to :data:`MARKDOWN_SUBSET`."""

MARKDOWN = MarkdownIt("commonmark").enable(["table", "strikethrough"]).disable("text_join")
"""
Markdown parser of the texts.

Tables and strikethrough aren't CommonMark: enabled to be reported. Escapes and entities stay tokens of their own
(``text_join`` disabled), to be reported too.
"""

MARKDOWN_SUBSET = frozenset((
	"paragraph_open", "paragraph_close", "bullet_list_open", "bullet_list_close", "ordered_list_open",
	"ordered_list_close", "list_item_open", "list_item_close", "blockquote_open", "blockquote_close", "inline", "text",
	"softbreak", "hardbreak", "code_inline", "em_open", "em_close", "strong_open", "strong_close", "link_open",
	"link_close"
))
"""
Tokens a text may consist of: paragraphs, unordered and ordered lists, block quotes, inline code, italic, bold, links
and hard line breaks.
"""

MARKDOWN_CONSTRUCTS = {
	"heading":     "a heading",
	"code_block":  "an indented code block",
	"fence":       "a fenced code block",
	"hr":          "a thematic break",
	"html_block":  "raw HTML",
	"html_inline": "raw HTML",
	"image":       "an image",
	"table":       "a table",
	"s":           "strikethrough",
}
"""Name of a construct outside the subset, per token type without ``_open``; others are named by their token type."""


@dataclass
class ReleaseReport:
	"""What was read for one release."""

	Version:      Version                                                  #: The release.
	Uploaded:     datetime                                                 #: Upload time of its first file.
	Published:    Nullable[str] = None                                     #: License the index resolves to, unaided.
	LicenseFile:  Nullable[str] = None                                     #: Archive member read as LICENSE file.
	TextHash:     Nullable[str] = None                                     #: Hash of the normalized LICENSE text.
	Declarations: frozenset[str] = field(default_factory=frozenset)        #: License declarations in source files.
	Statement:    Nullable[str] = None                                     #: License the override file states for it.
	StatementKey: Nullable[str] = None                                     #: Version expression of the key stating it.
	LicenseText:  Nullable[str] = None                                     #: Text of the LICENSE file read.
	Vendored:     dict[str, Nullable[str]] = field(default_factory=dict)   #: Vendored license file -> SPDX license, if known.
	InWheel:      frozenset[str] = field(default_factory=frozenset)        #: Vendored license files the wheel ships.
	SharedLibs:   frozenset[str] = field(default_factory=frozenset)        #: Directories of shared libraries the wheel bundles.
	Unlicensed:   frozenset[str] = field(default_factory=frozenset)        #: Vendored components without a license file in the wheel.

	@property
	def Fingerprint(self) -> tuple[Nullable[str], frozenset[str]]:
		"""
		Read-only property to return what two releases must share to be covered by one statement.

		:returns: The normalized LICENSE text's hash and the source declarations.
		"""
		return self.TextHash, self.Declarations


def normalizeLicenseText(text: str) -> str:
	"""
	Normalize a license text for comparison: copyright lines dropped, whitespace collapsed.

	A changed year or holder doesn't change the license's terms; every other change does.

	:param text: The license text.
	:returns:    The normalized text.
	"""
	lines = [line for line in text.splitlines() if "copyright" not in line.lower() and "(c)" not in line.lower()]
	return " ".join(" ".join(lines).split())


def resolvePublishedLicense(info: dict[str, Any]) -> Nullable[str]:
	"""
	Resolve what a release's metadata publishes, in the order the dependency resolver uses without an override.

	:param info: The ``info`` node of the release's PyPI JSON document.
	:returns:    The license expression, or ``None`` if nothing published resolves.
	"""
	candidates = []
	if (licenseExpression := info.get("license_expression", None)) is not None:
		candidates.append(licenseExpression)
	elif (licenseText := (info.get("license", None) or "").strip()) != "":
		candidates.append(licenseText)

	for classifier in info.get("classifiers", None) or ():
		if classifier.startswith("License ::"):
			if len(matches := LICENSES_BY_CLASSIFIER.get(classifier, ())) == 1:
				candidates.append(matches[0].SPDXIdentifier)

			break

	for candidate in candidates:
		try:
			return str(LicenseExpression.Parse(candidate))
		except (LicenseExpressionError, ValueError):
			continue

	return None


def readArchive(content: bytes, fileName: str) -> dict[str, bytes]:
	"""
	Read an sdist or a wheel in memory.

	:param content:  The archive.
	:param fileName: Its file name, which tells the format.
	:returns:        Content per member path.
	"""
	members = {}
	if fileName.endswith((".tar.gz", ".tgz")):
		with tarfile_open(fileobj=BytesIO(content), mode="r:gz") as archive:
			for member in archive.getmembers():
				if member.isfile() and (file := archive.extractfile(member)) is not None:
					members[member.name] = file.read()
	elif fileName.endswith((".whl", ".zip")):
		with ZipFile(BytesIO(content)) as archive:
			for name in archive.namelist():
				if not name.endswith("/"):
					members[name] = archive.read(name)

	return members


def findLicenseFiles(members: dict[str, bytes]) -> dict[str, str]:
	"""
	Return the license files of an archive: at the top level of an sdist, or in a wheel's own ``.dist-info``.

	A ``.dist-info`` deeper in the archive belongs to vendored code (``setuptools/_vendor/autocommand-2.2.2.dist-info``)
	or to a build environment packed by mistake (``.tox/``).

	:param members: The archive's members.
	:returns:       Text per member path.
	"""
	files = {}
	for name, content in members.items():
		path =       PurePosixPath(name)
		inDistInfo = path.parts[0].endswith(".dist-info")
		if LICENSE_FILE.match(path.name) and (len(path.parts) == 2 or inDistInfo):
			files[name] = content.decode("utf-8", "replace")

	return files


def findVendoredLicenseFiles(members: dict[str, bytes]) -> dict[str, str]:
	"""
	Return the license files below an archive's top level: a vendored component's license.

	A wheel's own license files (``*.dist-info/LICENSE``, ``*.dist-info/licenses/LICENSE``) are its top level.

	:param members: The archive's members.
	:returns:       Text per member path.
	"""
	files = {}
	for name, content in members.items():
		path =  PurePosixPath(name)
		depth = len(path.parts) - (1 if len(path.parts) > 2 and path.parts[1] == "licenses" else 0)
		if VENDORED_LICENSE_FILE.match(path.name) and depth > 2 and NOT_INSTALLED.isdisjoint(part.lower() for part in path.parts):
			files[name] = content.decode("utf-8", "replace")

	return files


def findUnlicensedComponents(members: dict[str, bytes]) -> frozenset[str]:
	"""
	Return the components in a wheel's vendor directories without a license file of their own.

	A component is a sub-directory (``_vendor/packaging``) or a module (``_vendor/six.py``) of a vendor directory. Its
	license file is below its directory, or in its ``.dist-info`` beside it (``_vendor/packaging-24.2.dist-info``).

	:param members: The wheel's members.
	:returns:       Component paths as :func:`componentPath` returns them, without a suffix.
	"""
	components = set()
	licensed =   set()
	for name in members:
		parts = PurePosixPath(name).parts
		for index, part in enumerate(parts[1:-1], start=1):
			if part.lower() in VENDOR_DIRECTORIES and NOT_INSTALLED.isdisjoint(directory.lower() for directory in parts[:index]):
				component = parts[index + 1]
				if component.endswith(".dist-info"):
					component = component.split("-")[0].split(".")[0]
				elif index + 2 == len(parts):
					if not component.endswith((".py", ".so", ".pyd")) or component == "__init__.py":
						break

					component = component.split(".")[0]

				path = "/".join((*parts[1:index + 1], component.replace("-", "_").lower()))
				if VENDORED_LICENSE_FILE.match(parts[-1]) and index + 2 < len(parts):
					licensed.add(path)
				else:
					components.add(path)
				break

	return frozenset(components - licensed)


def componentPath(name: str) -> str:
	"""
	Return a vendored license file's path relative to the package, the same for an sdist and a wheel.

	``aiohttp-3.14.5/vendor/llhttp/LICENSE`` and ``aiohttp-3.14.5.dist-info/licenses/vendor/llhttp/LICENSE`` are
	both ``vendor/llhttp/LICENSE``.

	:param name: The archive member's path.
	:returns:    The path below the archive's top level (and a wheel's ``licenses`` directory).
	"""
	parts = PurePosixPath(name).parts[1:]
	return "/".join(parts[1:] if len(parts) > 1 and parts[0] == "licenses" else parts)


def normalizeEquivalents(text: str) -> str:
	"""
	Unify the characters SPDX's matching guidelines consider equivalent.

	Every kind of quotation mark becomes ``"`` - TeX-style (two backticks, two apostrophes), typographic and single ones,
	a single backtick too (the GNU licenses quote ```Frob'``) - and the copyright symbol (U+00A9) becomes ``(c)``. A
	backtick left in a license text would be dropped as Markdown markup, while the template keeps it.

	:param text: A license text, or a template's literal text.
	:returns:    The text with one form of each.
	"""
	return re_sub("``|''|[`\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f']", '"', text).replace("\u00a9", "(c)")


def templateText(text: str) -> str:
	"""
	Translate a template's literal text into a regular expression, normalized like a license text.

	Equivalent characters are unified (:func:`normalizeEquivalents`); separator lines (``-------``) are dropped, as they are
	from a license text. The Free Software Foundation's address matches any address of its length, as SPDX's GPL-2.0
	templates write it (``<alt name="freeSoftwareFoundationAddress">``) and its LGPL-2.0 and LGPL-2.1 templates don't.

	:param text: Literal text of the template.
	:returns:    The escaped text.
	"""
	pieces = FSF_ADDRESS.split(re_sub(r"[-=_*~]{3,}", "", normalizeEquivalents(text)))
	return FSF_ADDRESS_PATTERN.join(re_escape(piece) for piece in pieces)


def templatePattern(element: Element) -> str:
	"""
	Translate an element of an SPDX license template into a regular expression.

	``<alt match="...">`` becomes its pattern, ``<optional>``, ``<copyrightText>`` and ``<titleText>`` become optional, a
	``<bullet>`` matches any short token, and whitespace matches any whitespace - as SPDX's matching guidelines say.

	:param element: The template element.
	:returns:       The regular expression of the element, its children and the text following it.
	"""
	tag = element.tag.removeprefix(SPDX_NAMESPACE)
	if tag == "alt":
		# '.+' runs to the end of a long text and backtracks; several of them multiply. A name or a version is short.
		bounded = re_sub(r"(?<!\\)\.([+*])", lambda match: ".{1,300}?" if match.group(1) == "+" else ".{0,300}?", element.get("match") or "")
		# The text following an alternative ends it at its first occurrence: atomic, else a failing match tries every
		# alternative at every later occurrence - exponentially (PSF-2.0 has 20 alternatives). An alternative ending the
		# template has no such text and keeps backtracking up to the template's end.
		# SPDX matches word by word: a template writing 'Copyright (c)<alt>' matches 'Copyright (c) 2001'.
		if (tail := element.tail or "").strip() != "":
			return f" ?(?>(?:{bounded}){templateText(tail)})"

		pattern = f" ?(?:{bounded})"
	elif tag == "bullet":
		pattern = r"(?:\S{1,6})?"
	else:
		pattern = templateText(element.text or "") + "".join(templatePattern(child) for child in element)
		if tag in ("optional", "copyrightText", "titleText"):
			pattern = f"(?:{pattern})?"

	return pattern + templateText(element.tail or "")


def requiredPhrases(element: Element) -> list[str]:
	"""
	Return the text an SPDX template requires: outside ``<alt>``, ``<optional>``, ``<copyrightText>``, ``<titleText>``.

	:param element: The template element.
	:returns:       The required text pieces of the element, its children and the text following it.
	"""
	tag = element.tag.removeprefix(SPDX_NAMESPACE)
	pieces = [] if tag in ("alt", "optional", "copyrightText", "titleText", "bullet") else [element.text or ""]
	if tag not in ("alt", "optional", "copyrightText", "titleText", "bullet"):
		for child in element:
			pieces.extend(requiredPhrases(child))

	return pieces + [element.tail or ""]


def compileTemplate(templateXML: bytes) -> Nullable[tuple[Pattern[str], str]]:
	"""
	Compile an SPDX matching template into a regular expression and the longest phrase it requires.

	The phrase (letters, digits and spaces) is checked before the regular expression runs: a text lacking it can't
	match, and a regular expression with many optional parts backtracks for long on a text it doesn't match.

	:param templateXML: The template, as published in ``spdx/license-list-XML``.
	:returns:           The regular expression and the phrase, or ``None`` if the source has no license text.
	"""
	if (text := xml_fromstring(templateXML).find(f".//{SPDX_NAMESPACE}text")) is None:
		return None

	body =    "".join(templatePattern(child) for child in text)
	# Anchored at both ends: up to 600 characters may precede the license (a title, copyright lines), not another
	# license; nothing may follow it, except a reformatted appendix of the Apache License (how to apply it, no terms) -
	# a Markdown heading without the template's period - or another notice of the same license (incorporated code).
	notice =  r".{0,600}?(?:" + re_sub(r"(?:\\\s|\s)+", " ?", body) + r")"
	# A notice followed by another one is atomic: re-splitting it for each try of the next one multiplies the tries.
	pattern = re_compile(r"(?s)(?:(?>" + notice + r") ?)*" + notice + r"(?: ?appendix: how to apply the apache license.*)? ?$", IGNORECASE)
	runs =    [" ".join(run.split()) for piece in requiredPhrases(text) for run in re_split(r"[^A-Za-z0-9\s]", piece)]
	return pattern, max(runs, key=len, default="").lower()


def matchesTemplate(template: Nullable[tuple[Pattern[str], str]], licenseText: str) -> bool:
	"""
	Check whether a license text matches a compiled SPDX matching template up to its end.

	Up to 600 characters before the match are allowed (a title, copyright lines), not another license before it; text
	after it is not allowed, as it would add terms - except further notices of the same license, each with up to 600
	characters before it (a LICENSE file naming the license of incorporated code).

	:param template:    The compiled template and its required phrase (:func:`compileTemplate`).
	:param licenseText: The license text.
	:returns:           ``True``, if the text matches.
	"""
	if template is None:
		return False

	pattern, phrase = template

	# SPDX's guidelines: list bullets, separator lines and any whitespace are equivalent; '.+' in an alternative must
	# not stop at a newline.
	normalized = re_sub(r"(?m)^\s*(?:[=*#~_.+-]\s*)+$", "", normalizeEquivalents(licenseText))
	# CPython's LICENSE (Python-2.0.1) opens with the history of Python's releases and ends the CNRI agreement with the
	# label of its former click-through button; SPDX's template has neither, and neither holds terms.
	normalized = re_sub(
		r"(?ms)^\s*A\. HISTORY OF THE SOFTWARE\s*$.*?^\s*B\. TERMS AND CONDITIONS FOR ACCESSING OR OTHERWISE USING PYTHON\s*$",
		"",
		normalized
	)
	normalized = re_sub(r"(?m)^\s*ACCEPT\s*$", "", normalized)
	# colorama's LICENSE.txt words BSD-3-Clause's third clause "nor those of its contributors", which SPDX's template
	# doesn't list among its wordings; the terms read the same (#83 Q1 a).
	normalized = re_sub(r"\bnor\s+those\s+of\s+its\s+contributors\b", "nor the names of its contributors", normalized, flags=IGNORECASE)
	# The Apache License's appendix (how to apply it, no terms) is widely copied with '{}' where SPDX's template has '[]'.
	normalized = normalized.replace('enclosed by brackets "{}"', 'enclosed by brackets "[]"')
	# Markup isn't part of a license text (LICENSE.md): links become their text, emphasis and heading marks are dropped.
	normalized = re_sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", normalized)
	normalized = re_sub(r"(?m)^\s*#+\s+", "", normalized)
	normalized = re_sub(r"(\*{1,2}|`)(?=\S)|(?<=\S)(\*{1,2}|`)", "", normalized)
	normalized = re_sub(r"\\([\\`*_{}\[\]()#+\-.!\"'])", r"\1", normalized)
	normalized = " ".join(re_sub(r"(?m)^\s*[*-]\s+", "", normalized).split())
	if phrase not in " ".join(re_sub(r"[^A-Za-z0-9\s]", " ", normalized).split()).lower():
		return False

	return pattern.match(normalized) is not None


def findTextViolations(text: str) -> list[str]:
	"""
	Return the Markdown constructs of a text outside the subset :data:`MARKDOWN_SUBSET`.

	:param text: The text of a ``justification`` or ``finding``.
	:returns:    One description per construct found, in order of appearance, with the first line of its block in the text.
	"""
	violations = []
	line =       1
	for token in MARKDOWN.parse(text):
		if token.map is not None:
			line = token.map[0] + 1

		for inner in (token, *(token.children or ())):
			if inner.type in MARKDOWN_SUBSET or inner.type.endswith("_close"):
				continue

			if inner.type == "text_special":
				construct = f"an {'escape' if inner.info == 'escape' else 'HTML entity'} '{inner.markup}'"
			else:
				construct = MARKDOWN_CONSTRUCTS.get(inner.type.removesuffix("_open"), f"'{inner.type}'")
			violations.append(f"{construct} (line {line})")

	return violations


def checkTexts(packages: dict[str, Any]) -> bool:
	"""
	Check every ``justification`` and ``finding`` of an override file: a string in the Markdown subset.

	A violation is reported as a GitHub Actions error annotation naming the entry's key, the field and the construct.

	:param packages: The ``packages`` node of the override file.
	:returns:        ``True``, if every text is a string in the subset.
	"""
	checked =    0
	violations = 0
	for key, entry in packages.items():
		for fieldName in TEXT_FIELDS:
			if (text := (entry or {}).get(fieldName, None)) is None:
				continue

			checked += 1
			if not isinstance(text, str):
				print(f"::error title=TextFormat::{key}: '{fieldName}' isn't a string, but of type '{getFullyQualifiedName(text)}'.")
				violations += 1
				continue

			for violation in findTextViolations(text):
				print(f"::error title=TextFormat::{key}: '{fieldName}' uses {violation}, which isn't in the Markdown subset.")
				violations += 1

	print(f"texts: {checked} checked, {violations} violation(s) of the Markdown subset")
	return violations == 0


def findSourceDeclarations(members: dict[str, bytes]) -> frozenset[str]:
	"""
	Return the license declarations found in an archive's source files.

	:param members: The archive's members.
	:returns:       One entry per declaration kind found, ``SPDX:<identifier>`` for an SPDX identifier.
	"""
	found = set()
	for name, content in members.items():
		if not name.endswith(SOURCE_SUFFIXES) or ".dist-info/" in name:
			continue

		text = content.decode("utf-8", "replace")
		for kind, pattern in DECLARATIONS.items():
			for match in pattern.finditer(text):
				found.add(f"SPDX:{match.group(1)}" if kind == "SPDX" else kind)

	return frozenset(found)


class Verifier:
	"""Reads releases from PyPI, caching the downloaded archives."""

	_session:  Session                                  #: HTTP session for PyPI.
	_cache:    Path                                     #: Directory of downloaded archives.
	_patterns: dict[str, Nullable[tuple[Pattern[str], str]]]  #: Compiled SPDX templates per license identifier.
	_known:    dict[str, Nullable[str]]                 #: Identified license per hash of a license text.

	def __init__(self, cache: Path) -> None:
		"""
		Initializes a verifier.

		:param cache: Directory of downloaded archives; created if missing.
		"""
		self._session =  Session()
		self._cache =    cache
		self._patterns = {}
		self._known =    {}
		cache.mkdir(parents=True, exist_ok=True)

	def _JSON(self, url: str) -> Any:
		"""
		Request a JSON document.

		:param url: URL of the document.
		:returns:   The parsed document.
		"""
		response = self._session.get(url, timeout=60)
		response.raise_for_status()
		return response.json()

	def _Archive(self, packageName: str, distribution: dict[str, Any]) -> dict[str, bytes]:
		"""
		Read a distribution file, downloading it into the cache once.

		:param packageName:  Name of the package, the cache's sub-directory.
		:param distribution: The file's node in the release's PyPI JSON document.
		:returns:            Content per member path.
		"""
		path = self._cache / packageName / distribution["filename"]
		if not path.exists():
			response = self._session.get(distribution["url"], timeout=120)
			response.raise_for_status()
			path.parent.mkdir(parents=True, exist_ok=True)
			with path.open("wb") as file:
				file.write(response.content)

		return readArchive(path.read_bytes(), distribution["filename"])

	def Template(self, identifier: str) -> bytes:
		"""
		Read an SPDX license's matching template, downloading it into the cache once.

		:param identifier: The SPDX license identifier.
		:returns:          The template's XML source.
		"""
		path = self._cache / "spdx" / f"{identifier}.xml"
		if not path.exists():
			response = self._session.get(SPDX_TEMPLATE_URL.format(identifier=identifier), timeout=60)
			response.raise_for_status()
			path.parent.mkdir(parents=True, exist_ok=True)
			with path.open("wb") as file:
				file.write(response.content)

		return path.read_bytes()

	def TemplatePattern(self, identifier: str) -> Nullable[tuple[Pattern[str], str]]:
		"""
		Return an SPDX license's compiled matching template, compiled once.

		:param identifier: The SPDX license identifier.
		:returns:          The compiled template and its required phrase, or ``None`` if SPDX publishes no template.
		"""
		if identifier not in self._patterns:
			try:
				self._patterns[identifier] = compileTemplate(self.Template(identifier))
			except HTTPError:
				self._patterns[identifier] = None

		return self._patterns[identifier]

	def IdentifyLicense(self, licenseText: str) -> Nullable[str]:
		"""
		Identify a license text by the SPDX matching templates of the licenses pyTooling knows.

		A vendored component's license text repeats in every release (setuptools vendors a dozen packages in 170
		releases), so each text is identified once.

		:param licenseText: The license text.
		:returns:           The SPDX identifier of the first template the text matches, or ``None``.
		"""
		key = sha256(licenseText.encode("utf-8", "replace")).hexdigest()
		if key not in self._known:
			self._known[key] = next(
				(identifier for identifier in SPDX_INDEX if matchesTemplate(self.TemplatePattern(identifier), licenseText)),
				None
			)

		return self._known[key]

	def Releases(self, packageName: str, windowStart: datetime) -> list[tuple[Version, datetime]]:
		"""
		Return the final releases in use during the window: uploaded in it, or the last one before it.

		:param packageName: Name of the package.
		:param windowStart: Start of the window.
		:returns:           Version and upload time of each release, oldest first.
		"""
		document = self._JSON(f"https://pypi.org/pypi/{packageName}/json")
		releases = []
		for versionString, files in document["releases"].items():
			try:
				version = Version(versionString)
			except InvalidVersion:
				continue

			if version.is_prerelease or len(files) == 0 or all(file.get("yanked", False) for file in files):
				continue

			uploaded = min(datetime.fromisoformat(file["upload_time_iso_8601"].replace("Z", "+00:00")) for file in files)
			releases.append((version, uploaded))

		releases.sort()
		before = [release for release in releases if release[1] < windowStart]
		return before[-1:] + [release for release in releases if release[1] >= windowStart]

	def Read(self, packageName: str, version: Version, uploaded: datetime, licenseFileName: str) -> ReleaseReport:
		"""
		Read one release: its published license, its LICENSE file, and the declarations in its source files.

		:param packageName:     Name of the package.
		:param version:         The release.
		:param uploaded:        Its upload time.
		:param licenseFileName: Preferred LICENSE file name (from the statement's ``licenseURL``), or ``""``.
		:returns:               What was read.
		"""
		document = self._JSON(f"https://pypi.org/pypi/{packageName}/{version}/json")
		report = ReleaseReport(version, uploaded, resolvePublishedLicense(document["info"]))

		sdists = [file for file in document["urls"] if file["packagetype"] == "sdist"]
		wheels = [file for file in document["urls"] if file["filename"].endswith(".whl")]
		# The wheel most installations get: a Linux x86-64 binary wheel, else a pure one, else any.
		wheels.sort(key=lambda file: (
			"manylinux" not in file["filename"] or "x86_64" not in file["filename"],
			not file["filename"].endswith("none-any.whl")
		))

		for distribution in sdists[:1] + wheels[:1]:
			members = self._Archive(packageName, distribution)
			if len(licenseFiles := findLicenseFiles(members)) > 0:
				preferred =          [name for name in licenseFiles if PurePosixPath(name).name == licenseFileName]
				report.LicenseFile = sorted(preferred or licenseFiles, key=lambda name: (name.count("/"), name))[0]
				report.LicenseText = licenseFiles[report.LicenseFile]
				report.TextHash =    sha256(normalizeLicenseText(licenseFiles[report.LicenseFile]).encode()).hexdigest()[:16]
				break

		vendored: dict[str, str] = {}
		for distribution in sdists[:1]:
			vendored.update((componentPath(path), text) for path, text in findVendoredLicenseFiles(self._Archive(packageName, distribution)).items())

		inWheel: set[str] = set()
		for distribution in wheels[:1]:
			members = self._Archive(packageName, distribution)
			for path, text in findVendoredLicenseFiles(members).items():
				vendored[componentPath(path)] = text
				inWheel.add(componentPath(path))

			report.SharedLibs = frozenset(name.split("/")[0] for name in members if name.split("/")[0].endswith(".libs"))
			report.Unlicensed = findUnlicensedComponents(members)

		report.Vendored = {path: self.IdentifyLicense(text) for path, text in vendored.items()}
		report.InWheel =  frozenset(inWheel)

		for distribution in wheels[:1] or sdists[:1]:
			report.Declarations = findSourceDeclarations(self._Archive(packageName, distribution))

		return report


def verifyOverrideFile(overrideFile: Path, windowStart: datetime, cache: Path, offline: bool = False) -> bool:
	"""
	Verify every license statement and every text of an override file and print a report per package.

	:param overrideFile: The override file.
	:param windowStart:  Start of the window of releases in use.
	:param cache:        Directory of downloaded archives.
	:param offline:      Optional, check only the texts and that every statement parses, without reading PyPI. Default:
	                     ``False``.
	:returns:            ``True``, if every statement is verified and every text is in the Markdown subset.
	"""
	overrides = LicenseOverrides.FromFile(overrideFile)
	packages =  YAML(typ="safe").load(overrideFile).get("packages", None) or {}
	verifier =  Verifier(cache)

	# Every package the file names, by the name the override file's own key parser reads.
	names = dict.fromkeys(LicenseOverrides._SplitKey(key)[0] for key in packages)

	verified = checkTexts(packages)
	for key, entry in packages.items():
		if (statement := (entry or {}).get("license", None)) is not None:
			try:
				LicenseExpression.Parse(statement)
			except (LicenseExpressionError, ValueError) as ex:
				print(f"::error title=UnparsableStatement::{key}: {ex}")
				verified = False

	if offline:
		return verified

	for name in names:
		licenseFileName = PurePosixPath(overrides.LicenseURLOf(name) or "").name
		reports = []
		for version, uploaded in verifier.Releases(name, windowStart):
			report = verifier.Read(name, version, uploaded, licenseFileName)
			semanticVersion = SemanticVersion.Parse(str(version))
			report.Statement = overrides.LicenseOf(name, semanticVersion)
			# Two keys may state the same license for different ranges; each is verified on its own.
			if (statement := overrides._Lookup(overrides._licenses, name, semanticVersion)) is not None:
				report.StatementKey = str(statement[0])
			reports.append(report)

		verified &= printPackage(name, reports)
		verified &= printTemplateMatches(verifier, reports)
		verified &= printCoverage(verifier, name, reports)

	return verified


def printCoverage(verifier: Verifier, name: str, reports: Iterable[ReleaseReport]) -> bool:
	"""
	Print a package's coverage: which license each release resolves to, and the findings a human has to read.

	A release's license is the statement covering it, else what the index publishes. Failures, reported as GitHub
	Actions error annotations: a vendored license the release's license doesn't name. Warnings, as warning annotations:
	the same for a release without a license file of its own (``CriticalVendoredLicense``: no statement can cover it), a
	release resolved by neither, a vendored license file no template identifies, a vendored component without a license
	file, a LICENSE file not matching the template of the single license the index resolves.

	:param verifier: Reads the templates.
	:param name:     Name of the package.
	:param reports:  Its releases, oldest first.
	:returns:        ``True``, if every vendored license is named.
	"""
	reports =  list(reports)
	byStatement = [report for report in reports if report.Statement is not None]
	byIndex =     [report for report in reports if report.Statement is None and report.Published is not None]
	gaps =        [report for report in reports if report.Statement is None and report.Published is None]
	print(
		f"   coverage: {len(reports)} releases - {len(byStatement)} by a statement, {len(byIndex)} by the index, "
		f"{len(gaps)} unresolved"
	)

	if len(gaps) > 0:
		versions = ", ".join(str(report.Version) for report in gaps)
		print(f"::warning title=Unresolved::{name}: no statement covers and the index doesn't resolve {versions}.")

	covered = True
	for report in reports:
		resolved = report.Statement if report.Statement is not None else report.Published
		named =    {token for token in EXPRESSION_TOKEN.findall(resolved or "") if token not in ("AND", "OR", "WITH")}
		for path, identifier in report.Vendored.items():
			if path not in report.InWheel:
				if identifier is None or identifier not in named:
					print(
						f"::warning title=VendoredSource::{name} {report.Version}: '{path}' ({identifier or 'no SPDX template'}) is in the "
						f"sdist only - compiled in or not installed? Read by a human."
					)
			elif identifier is None:
				print(f"::warning title=VendoredLicense::{name} {report.Version}: '{path}' in the wheel matches no SPDX template known.")
			elif identifier not in named and report.LicenseText is None:
				# Without a license file of its own, no statement can cover the release: a human reads it.
				print(
					f"::warning title=CriticalVendoredLicense::{name} {report.Version}: '{path}' in the wheel is {identifier}, not named "
					f"by '{resolved}' - the release ships no license file of its own, so no statement covers it. Read by a human."
				)
			elif identifier not in named:
				print(f"::error title=VendoredLicense::{name} {report.Version}: '{path}' in the wheel is {identifier}, not named by '{resolved}'.")
				covered = False

		for directory in sorted(report.SharedLibs):
			print(
				f"::warning title=SharedLibraries::{name} {report.Version}: the wheel bundles shared libraries ('{directory}'), "
				f"their licenses aren't checked."
			)

	unlicensed: dict[str, list[str]] = {}
	for report in reports:
		for component in report.Unlicensed:
			unlicensed.setdefault(component, []).append(str(report.Version))

	for component, versions in unlicensed.items():
		print(
			f"::warning title=VendoredWithoutLicense::{name}: '{component}' in the wheel ships no license file of its own in "
			f"{', '.join(versions)} - read by a human."
		)

	unmatched = [
		str(report.Version) for report in byIndex
		if SINGLE_LICENSE.match(report.Published) is not None and report.LicenseText is not None
		and not matchesTemplate(verifier.TemplatePattern(report.Published), report.LicenseText)
	]
	if len(unmatched) > 0:
		versions = ", ".join(unmatched)
		print(f"::warning title=IndexLicense::{name}: LICENSE doesn't match the template of the license the index resolves in {versions}.")

	return covered


def printTemplateMatches(verifier: Verifier, reports: Iterable[ReleaseReport]) -> bool:
	"""
	Match each statement naming one SPDX license against its SPDX template, with the newest release it covers.

	A compound statement and a ``LicenseRef-``, which SPDX publishes no template for, are reported to be read by a human.

	:param verifier: Reads the templates.
	:param reports:  A package's releases, oldest first.
	:returns:        ``True``, if every such statement matches its template.
	"""
	newest: dict[str, ReleaseReport] = {}
	for report in reports:
		if report.StatementKey is not None and report.LicenseText is not None:
			newest[report.StatementKey] = report

	matched = True
	for report in newest.values():
		statement = report.Statement
		if SINGLE_LICENSE.match(statement) is None:
			print(f"   template {statement}: compound statement - read by a human")
		elif statement.startswith(LICENSE_REF):
			print(f"   template {statement}: no SPDX template for a LicenseRef- - read by a human")
		elif matchesTemplate(verifier.TemplatePattern(statement), report.LicenseText):
			print(f"   template {statement}: matches {report.LicenseFile} of {report.Version}")
		else:
			print(f"   template {statement}: DOESN'T MATCH {report.LicenseFile} of {report.Version}")
			matched = False

	return matched


def findUnstatedDeclarations(statement: str, declarations: Iterable[str]) -> list[str]:
	"""
	Return the declarations found in the source files that a statement doesn't name.

	:param statement:    The license expression stated.
	:param declarations: The declarations found.
	:returns:            The declarations the statement misses, sorted.
	"""
	unstated = []
	for declaration in declarations:
		if declaration.startswith("SPDX:"):
			if declaration[5:] not in statement:
				unstated.append(declaration)
		elif not any(prefix in statement for prefix in STATED_AS[declaration]):
			unstated.append(declaration)

	return sorted(unstated)


def printPackage(name: str, reports: Iterable[ReleaseReport]) -> bool:
	"""
	Print one package's releases and check its statements.

	A statement's reference is the newest release it covers; every release it covers must share its fingerprint.

	:param name:    Name of the package.
	:param reports: Its releases, oldest first.
	:returns:       ``True``, if every statement of the package is verified.
	"""
	reports = list(reports)
	references = {}
	for report in reports:
		if report.StatementKey is not None:
			references[report.StatementKey] = report.Fingerprint

	print(f"== {name}")
	verified = True
	for report in reports:
		if report.Statement is None:
			verdict = "-"
		elif report.TextHash is None:
			verdict =  "NO LICENSE FILE"
			verified = False
		elif report.Fingerprint != references[report.StatementKey]:
			verdict =  "DIFFERS"
			verified = False
		elif len(unstated := findUnstatedDeclarations(report.Statement, report.Declarations)) > 0:
			verdict =  f"UNSTATED {', '.join(unstated)}"
			verified = False
		else:
			verdict = "verified"

		declarations = ", ".join(sorted(report.Declarations)) or "-"
		print(
			f"   {str(report.Version):14} {report.Uploaded:%Y-%m-%d}  statement={str(report.Statement):40} "
			f"published={str(report.Published):24} {verdict:16} text={report.TextHash} declarations={declarations}"
		)

	return verified


def main() -> None:
	"""Parse the command line and verify the override file."""
	parser = ArgumentParser(description="Verify the license statements of a package override file against PyPI.")
	parser.add_argument("overrideFile", type=Path, help="The package override file (YAML).")
	parser.add_argument("--years", type=int, default=5, help="Window of releases in use, in years. Default: 5.")
	parser.add_argument(
		"--cache",
		type=Path,
		default=Path(gettempdir()) / "pyTooling-VerifyPackageOverrides",
		help="Directory of downloaded archives."
	)
	parser.add_argument(
		"--offline",
		action="store_true",
		help="Check only the texts and that every statement parses, without reading PyPI."
	)
	arguments = parser.parse_args()

	windowStart = datetime.now(timezone.utc) - timedelta(days=365 * arguments.years)
	sys_exit(0 if verifyOverrideFile(arguments.overrideFile, windowStart, arguments.cache, arguments.offline) else 1)


if __name__ == "__main__":
	main()
