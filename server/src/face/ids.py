"""The numbers of photos, faces, people and so on, as they arrive from outside."""

from typing import Annotated

from pydantic import Field

LARGEST_ID = 2**63 - 1  # what the database can hold

Id = Annotated[int, Field(ge=1, le=LARGEST_ID)]
