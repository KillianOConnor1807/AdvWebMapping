# ------------------------------------------------------------
# permissions policy header
# ------------------------------------------------------------


# tells browsers which powerful features pages may use: only geolocation is allowed
# (for the "use my location" button), everything else is blocked
class PermissionsPolicyMiddleware:

    # the header value sent with every response
    POLICY = "geolocation=(self), camera=(), microphone=(), payment=(), usb=()"

    # django passes in the next step in the chain when the server starts
    def __init__(self, get_response):
        self.get_response = get_response

    # runs for every request: build the response, then add the header unless a view already set one
    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Permissions-Policy", self.POLICY)
        return response
