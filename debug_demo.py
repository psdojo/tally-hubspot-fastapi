def add_name(name, names=[]):
    names.append(name)
    return names


print(add_name("Mia"))  # ['Mia']
print(add_name("Leo"))  # ['Mia', 'Leo'] -- same list reused


def add_name_safely(name, names=None):
    if names is None:
        names = []
    names.append(name)
    return names


print(add_name_safely("Mia"))  # ['Mia']
print(add_name_safely("Leo"))  # ['Leo'] -- a new list
