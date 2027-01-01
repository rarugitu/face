"""Who may use each route of the API. This is the only place that says so.

The guard in login.py looks here before every request. A route that is missing is only for the
owner, and a test fails until somebody has thought about it and added it.
"""

from enum import StrEnum


class Who(StrEnum):
    ANYONE = "anyone"  # also without a login
    # Also without a login, if the owner allows it. Only for looking and searching.
    VISITOR = "visitor"
    FAMILY = "family"  # everyone with an account
    # Everyone for what they did themselves, and the owner for everything. The guard cannot know
    # whose a thing is, so the route itself has to check that.
    OWN = "own"
    OWNER = "owner"
    # A command that the owner allowed to help with scanning, and nobody else. It has a token of
    # its own, which is good for no other route. A login of the website is not good for these.
    HELPER = "helper"


RIGHTS = {
    # These tell a visitor nothing except whether the app is running and has an owner.
    "GET /api/health": Who.ANYONE,
    "GET /api/session": Who.ANYONE,
    "POST /api/setup": Who.ANYONE,
    "POST /api/login": Who.ANYONE,
    "GET /api/login/iam": Who.ANYONE,
    "GET /api/login/iam/back": Who.ANYONE,
    # A command asks to help with scanning. It gets nothing until the owner allows it.
    "POST /api/helper/login": Who.ANYONE,
    "POST /api/helper/login/token": Who.ANYONE,
    # What it may do then
    "POST /api/helper/photos": Who.HELPER,
    "PUT /api/helper/photos/{key}": Who.HELPER,
    "POST /api/helper/alive": Who.HELPER,
    "POST /api/helper/stop": Who.HELPER,
    # Allowing it, and ending that
    "GET /api/helpers": Who.OWNER,
    "POST /api/helpers": Who.OWNER,
    "DELETE /api/helpers/{helper_id}": Who.OWNER,
    # Logins and accounts
    "POST /api/logout": Who.FAMILY,
    "POST /api/password": Who.OWNER,
    "GET /api/accounts": Who.OWNER,
    "DELETE /api/accounts/{account_id}": Who.OWNER,
    "PUT /api/visitors": Who.OWNER,
    # The connected folders. Their photos were added by the owner, so only the owner removes them.
    "GET /api/folder": Who.OWNER,
    "POST /api/folder/check": Who.OWNER,
    "POST /api/folder/remove": Who.OWNER,
    "POST /api/folder/forget": Who.OWNER,
    # Whether there are good backups, and how much space Face takes
    "GET /api/backup": Who.OWNER,
    "GET /api/space": Who.OWNER,
    # Photos
    "GET /api/uploads": Who.FAMILY,
    "POST /api/uploads": Who.FAMILY,
    "DELETE /api/uploads/{file_id}": Who.OWN,
    "GET /api/scan": Who.VISITOR,
    "GET /api/photos": Who.VISITOR,
    "GET /api/photos/{photo_id}": Who.VISITOR,
    "GET /api/photos/{photo_id}/preview": Who.VISITOR,
    "GET /api/photos/{photo_id}/stills/{at_ms}": Who.VISITOR,
    "GET /api/photos/{photo_id}/neighbours": Who.VISITOR,
    "GET /api/photos/{photo_id}/full": Who.VISITOR,
    "GET /api/photos/{photo_id}/movie": Who.VISITOR,
    "GET /api/photos/{photo_id}/original": Who.VISITOR,
    "GET /api/photos/{photo_id}/original/state": Who.VISITOR,
    # Searching
    "GET /api/search": Who.VISITOR,
    "GET /api/search/choices": Who.VISITOR,
    "GET /api/search/similar": Who.VISITOR,
    "POST /api/search/similar": Who.VISITOR,
    "POST /api/search/example": Who.VISITOR,
    # The map. Whoever sees the photos also sees where they were taken (U5).
    "GET /api/map": Who.VISITOR,
    "GET /api/map/photos": Who.VISITOR,
    "GET /api/map/places": Who.VISITOR,
    # Saying that a copy is not the same picture. Anyone can say so, as about people.
    "POST /api/photos/{photo_id}/different": Who.FAMILY,
    "DELETE /api/photos/{photo_id}/different/{said}": Who.OWN,
    # Photos that look alike. Everyone with an account chooses, and visitors do not see it (G4).
    "GET /api/lookalikes": Who.FAMILY,
    "GET /api/lookalikes/report": Who.FAMILY,
    "GET /api/lookalikes/report.csv": Who.FAMILY,
    "GET /api/lookalikes/{photo_id}": Who.FAMILY,
    "PUT /api/lookalikes/{photo_id}/favourite": Who.FAMILY,
    "DELETE /api/lookalikes/{photo_id}/favourite": Who.FAMILY,
    "PUT /api/lookalikes/{photo_id}/kept": Who.FAMILY,
    "DELETE /api/lookalikes/{photo_id}/kept": Who.FAMILY,
    "PUT /api/lookalikes/{photo_id}/all-kept": Who.FAMILY,
    "DELETE /api/lookalikes/{photo_id}/all-kept": Who.FAMILY,
    # Naming and correcting people. Families do that together (U6).
    "GET /api/people": Who.VISITOR,
    "POST /api/people": Who.FAMILY,
    "POST /api/people/hide": Who.FAMILY,
    "GET /api/people/{person_id}": Who.VISITOR,
    # Cannot be undone, and takes the answers of everyone along.
    "DELETE /api/people/{person_id}": Who.OWNER,
    "PUT /api/people/{person_id}/name": Who.FAMILY,
    "POST /api/people/{person_id}/merge": Who.FAMILY,
    "GET /api/people/{person_id}/faces": Who.VISITOR,
    "POST /api/people/{person_id}/faces": Who.FAMILY,
    "POST /api/people/{person_id}/faces/remove": Who.FAMILY,
    "PUT /api/people/{person_id}/picture": Who.FAMILY,
    "DELETE /api/people/{person_id}/picture": Who.FAMILY,
    "GET /api/faces/{face_id}": Who.VISITOR,
    "POST /api/faces/undo": Who.OWN,
    "GET /api/faces/{face_id}/picture": Who.VISITOR,
    "GET /api/faces/{face_id}/history": Who.FAMILY,
    "POST /api/faces/{face_id}/history/undo": Who.OWN,
    "GET /api/questions": Who.FAMILY,
    "POST /api/questions/answers": Who.FAMILY,
    "POST /api/questions/answers/{answer_id}/undo": Who.OWN,
}

# Without {}, so that gate.py can compare addresses with them.
VISITOR_POSTS = {
    route.split(" ")[1]
    for route, who in RIGHTS.items()
    if who is Who.VISITOR and route.startswith("POST ")
}
# What only a helper may use, except for its login. No other address starts like this.
FOR_HELPERS = "/api/helper/"
OPEN_ROUTES = {route.split(" ")[1] for route, who in RIGHTS.items() if who is Who.ANYONE}


def who_may(method: str, path: str | None) -> Who:
    return RIGHTS.get(f"{method} {path}", Who.OWNER)
