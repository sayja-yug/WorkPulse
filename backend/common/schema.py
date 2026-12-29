"""Shared OpenAPI helpers for v1 endpoints."""


def fields(kind, names):
    return {name: {'type': kind} for name in names.split()}


def obj(**properties):
    return {'type': 'object', 'properties': properties}


def success(data):
    return obj(success={'type': 'boolean'}, data=data)


def responses(schema, *, paginated=False, not_found=False):
    error = obj(success={'type': 'boolean'}, error=obj(
        code={'type': 'string'}, message={'type': 'string'},
        details={'oneOf': [{'type': 'object'}, {'type': 'array', 'items': {}}]},
    ))
    result = {200: schema, 400: error, 401: error, 403: error}
    if paginated or not_found:
        result[404] = error
    return result


DAY = {'type': 'string', 'format': 'date'}
LINK = {'type': 'string', 'nullable': True}


def page(row, **extra):
    return obj(count={'type': 'integer'}, next=LINK, previous=LINK,
               results={'type': 'array', 'items': row}, **extra)


def data_page(row, **extra):
    return obj(count={'type': 'integer'}, next=LINK, previous=LINK,
               data={'type': 'array', 'items': row}, **extra)
