"""Who may use each route of the API. This is the only place that says so.

The guard in login.py looks here before every request. A route that is missing is only for the
owner, and a test fails until somebody has thought about it and added it.
"""

from enum import StrEnum


class Who(StrEnum):
    ANYONE = "anyone"  # also without a login
    NEW = "new"  # also with a first password, before choosing an own one
    FAMILY = "family"  # everyone with an account
    # Everyone for what they did themselves, and the owner for everything. The guard cannot know
    # whose a thing is, so the route itself has to check that.
    OWN = "own"
    OWNER = "owner"


RIGHTS = {
    # These tell a visitor nothing except whether the app is running and has an owner.
    "GET /api/health": Who.ANYONE,
    "GET /api/session": Who.ANYONE,
    "POST /api/setup": Who.ANYONE,
    "POST /api/login": Who.ANYONE,
    # Logins and accounts
    "POST /api/logout": Who.NEW,
    "POST /api/password": Who.NEW,
    "GET /api/accounts": Who.OWNER,
    "POST /api/accounts": Who.OWNER,
    "POST /api/accounts/{account_id}/password": Who.OWNER,
    "DELETE /api/accounts/{account_id}": Who.OWNER,
    # The connected folder. Its photos were added by the owner, so only the owner removes them.
    "GET /api/folder": Who.OWNER,
    "POST /api/folder/check": Who.OWNER,
    "POST /api/folder/remove": Who.OWNER,
    # Photos
    "GET /api/uploads": Who.FAMILY,
    "POST /api/uploads": Who.FAMILY,
    "DELETE /api/uploads/{file_id}": Who.OWN,
    "GET /api/scan": Who.FAMILY,
    "GET /api/photos": Who.FAMILY,
    "GET /api/photos/{photo_id}": Who.FAMILY,
    "GET /api/photos/{photo_id}/preview": Who.FAMILY,
    "GET /api/photos/{photo_id}/neighbours": Who.FAMILY,
    "GET /api/photos/{photo_id}/full": Who.FAMILY,
    "GET /api/photos/{photo_id}/original": Who.FAMILY,
    "GET /api/photos/{photo_id}/original/state": Who.FAMILY,
    # Searching
    "GET /api/search": Who.FAMILY,
    "GET /api/search/choices": Who.FAMILY,
    "GET /api/search/similar": Who.FAMILY,
    "POST /api/search/similar": Who.FAMILY,
    "POST /api/search/example": Who.FAMILY,
    # The map. Everyone sees all photos (U5), and so also where they were taken.
    "GET /api/map": Who.FAMILY,
    "GET /api/map/photos": Who.FAMILY,
    "GET /api/map/places": Who.FAMILY,
    # Naming and correcting people. Families do that together (U6).
    "GET /api/people": Who.FAMILY,
    "POST /api/people": Who.FAMILY,
    "POST /api/people/hide": Who.FAMILY,
    "GET /api/people/{person_id}": Who.FAMILY,
    # Cannot be undone, and takes the answers of everyone along.
    "DELETE /api/people/{person_id}": Who.OWNER,
    "PUT /api/people/{person_id}/name": Who.FAMILY,
    "POST /api/people/{person_id}/merge": Who.FAMILY,
    "GET /api/people/{person_id}/faces": Who.FAMILY,
    "POST /api/people/{person_id}/faces": Who.FAMILY,
    "POST /api/people/{person_id}/faces/remove": Who.FAMILY,
    "PUT /api/people/{person_id}/picture": Who.FAMILY,
    "DELETE /api/people/{person_id}/picture": Who.FAMILY,
    "GET /api/faces/{face_id}": Who.FAMILY,
    "POST /api/faces/undo": Who.OWN,
    "GET /api/faces/{face_id}/picture": Who.FAMILY,
    "GET /api/faces/{face_id}/history": Who.FAMILY,
    "POST /api/faces/{face_id}/history/undo": Who.OWN,
    "GET /api/questions": Who.FAMILY,
    "POST /api/questions/answers": Who.FAMILY,
    "POST /api/questions/answers/{answer_id}/undo": Who.OWN,
}

OPEN_ROUTES = {route.split(" ")[1] for route, who in RIGHTS.items() if who is Who.ANYONE}


def who_may(method: str, path: str | None) -> Who:
    return RIGHTS.get(f"{method} {path}", Who.OWNER)
