from uuid import UUID


def is_uuid(uuid: str) -> bool:
    # After extracting uuid and format:
    try:
        UUID(uuid)
    except ValueError:
        return False
    return True
