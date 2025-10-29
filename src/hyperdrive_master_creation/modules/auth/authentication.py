from more_sso import validate_token,JWTValidationError


def is_authorized(access_token:str)->str:
    if not access_token:
        raise Exception("unauthorized")
    try:
        user  = validate_token(access_token)
        user = user['permissions'] | {"role":user['permissions']['role']} | {"user_id":user['user_id']}
        return user
    except JWTValidationError as e:
        raise Exception("unauthorized")