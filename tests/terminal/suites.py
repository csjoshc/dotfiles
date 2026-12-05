"""Suite membership both catalog and review read, below both so neither imports the other."""

from scenarios.appearance import CASES as APPEARANCE_CASES
from scenarios.macros import MACRO_CASES
from scenarios.native import CASES

SUITES = {'Native': CASES, 'Macros': MACRO_CASES, 'Appearance': APPEARANCE_CASES}
# Reports and group manifests record the frontend so evidence names the adapter it came from.
FRONTENDS = ('WezTerm',)
