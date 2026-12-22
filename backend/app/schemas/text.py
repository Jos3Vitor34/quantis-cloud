"""Text checks shared by the request schemas."""

from pydantic import AfterValidator


def _without_nul[Text: (str, str | None)](value: Text) -> Text:
    if value is not None and "\x00" in value:
        raise ValueError("NUL characters are not allowed")
    return value


# PostgreSQL text and JSONB cannot hold a NUL character: without this check it is a database error,
# so a 500. Put it last in `Annotated[...]`, or the constraints drop out of the JSON schema.
STORABLE = AfterValidator(_without_nul)
