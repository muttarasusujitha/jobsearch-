"""Registry of supported platforms.

To add a site (Indeed, Foundit, Y Combinator, Hiring.cafe, Himalayas...), subclass
`Platform` in a new module and add it to PLATFORMS.
"""

from __future__ import annotations

from .amazon import Amazon
from .ashby import Ashby
from .base import Platform
from .career_sites import CareerSites
from .greenhouse import Greenhouse
from .google_careers import GoogleCareers
from .flipkart import Flipkart
from .hp import HP
from .ibm import IBM
from .lever import Lever
from .linkedin import LinkedIn
from .microsoft import Microsoft
from .naukri import Naukri
from .successfactors import SuccessFactors
from .smartrecruiters import SmartRecruiters
from .tcs import TCS
from .wellfound import Wellfound
from .workday import Workday
from .zoho import Zoho

PLATFORMS: dict[str, type[Platform]] = {
    cls.name: cls
    for cls in (Greenhouse, Lever, Ashby, Workday, SuccessFactors, SmartRecruiters, IBM, Microsoft, HP, TCS, Zoho, GoogleCareers, Flipkart, CareerSites, Amazon, LinkedIn, Naukri, Wellfound)
}

__all__ = ["PLATFORMS", "Platform"]
