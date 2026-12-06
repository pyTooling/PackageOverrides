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
Check that the override file states the release a release pull-request names.

The statements are released as a collection, named by the release date as a calendar version ``YYYY.MM.DD``. A release
pull-request is titled with the version, and the file states it as ``release``. Both are compared as calendar versions, so
``v2026.12.06`` and ``2026.12.6`` name the same release.

Exit code 0: the file states the release. Exit code 1: it states another one, none, or the version isn't a calendar version.
A mismatch is also reported as a GitHub Actions error annotation.

Usage::

   python tools/CheckReleaseVersion.py PackageOverrides.yaml v2026.12.6
"""
from argparse                    import ArgumentParser
from pathlib                     import Path
from sys                         import exit as sys_exit

from pyTooling.Dependency.Python import LicenseOverrides
from pyTooling.Versioning        import CalendarVersion


def checkReleaseVersion(overrideFile: Path, version: str) -> bool:
	"""
	Check that an override file states a release.

	:param overrideFile: The override file.
	:param version:      The release's version, as the release pull-request names it (``v2026.12.6``).
	:returns:            ``True``, if the file states that release.
	"""
	try:
		expected = CalendarVersion.Parse(version)
	except ValueError:
		print(f"::error title=NoCalendarVersion::'{version}' isn't a calendar version YYYY.MM.DD.")
		return False

	if (stated := LicenseOverrides.FromFile(overrideFile).Release) is None:
		print(f"::error title=NoRelease::'{overrideFile}' states no 'release'; the release pull-request is '{version}'.")
		return False
	elif stated != expected:
		print(f"::error title=ReleaseMismatch::'{overrideFile}' states release '{stated}'; the release pull-request is '{version}'.")
		return False

	print(f"'{overrideFile}' states release '{stated}', as the release pull-request '{version}'.")
	return True


def main() -> None:
	"""Parse the command line and check the release."""
	parser = ArgumentParser(description="Check that the override file states the release a release pull-request names.")
	parser.add_argument("overrideFile", type=Path, help="The package override file (YAML).")
	parser.add_argument("version", help="The release's version, as the release pull-request names it, e.g. 'v2026.12.6'.")
	arguments = parser.parse_args()

	sys_exit(0 if checkReleaseVersion(arguments.overrideFile, arguments.version) else 1)


if __name__ == "__main__":
	main()
