def snack_to_camel_case(text: str):
    """
    Function created to convert snack case to camel case.
    """
    return "".join([w.title() if i > 0 else w for i, w in enumerate(text.split("_"))])