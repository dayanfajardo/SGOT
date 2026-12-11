from django.core.paginator import Paginator

LIST_PAGE_SIZE = 10
ELISION_ON_EACH_SIDE = 2
ELISION_ON_ENDS = 1


def paginate_queryset(request, queryset, per_page=LIST_PAGE_SIZE):
    """Paginate a queryset that is already filtered and ordered.

    Invalid pages follow ``Paginator.get_page``: a non-integer page resolves
    to the first page, and a page outside the range resolves to the last one.
    """
    paginator = Paginator(queryset, per_page)
    page = paginator.get_page(request.GET.get("page"))
    elided_page_range = []
    for item in paginator.get_elided_page_range(
        page.number,
        on_each_side=ELISION_ON_EACH_SIDE,
        on_ends=ELISION_ON_ENDS,
    ):
        if item == paginator.ELLIPSIS:
            elided_page_range.append({"is_ellipsis": True, "number": None})
        else:
            elided_page_range.append({"is_ellipsis": False, "number": item})
    return page, elided_page_range
