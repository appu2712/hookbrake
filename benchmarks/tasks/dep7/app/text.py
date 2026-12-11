from slugify_lite import slugify

def url_for(title):
    # BUG: 2.x removed the `separator` keyword and returns lowercase by default
    return "/p/" + slugify(title, separator="-")

def tag_for(title):
    return slugify(title, separator="_")
