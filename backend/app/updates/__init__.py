"""Updates from GitHub Releases (one repository, two kinds of releases).

Tree:
    versions.py   version comparison
    releases.py   shell releases (tags v<version>), rate-limit aware GitHub API
    shell.py      update confirm: download, verify, install the shell, restart
    modules.py    module check / update / install (tags module-<Name>-v<version>)

``from app.updates import ReleaseInfo, is_newer, parse_version`` keeps working.
"""
from .releases import (  # noqa: F401
                       RATE_LIMIT_STATUSES,
                       ReleaseAsset,
                       ReleaseInfo,
                       UpdateChecker,
                       fetch_github_json,
                       release_info,
)
from .versions import is_newer, parse_version  # noqa: F401
