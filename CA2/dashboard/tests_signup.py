# ------------------------------------------------------------
# sign-up tests
# ------------------------------------------------------------

from django.contrib.auth.models import User
from django.contrib.gis.geos import Point
from django.test import TestCase, override_settings

from gyms.models import Gym

# the api's rate limiting uses a database cache table the test database doesn't have
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
GOOD = {"username": "newfighter", "password1": "Muay-Thai-2026!", "password2": "Muay-Thai-2026!"}


# ------------------------------------------------------------
# sign-up
# ------------------------------------------------------------

@override_settings(CACHES=LOCMEM)
class SignupTests(TestCase):
    # checks: login page links to signup
    def test_login_page_links_to_signup(self):
        r = self.client.get("/accounts/login/")
        self.assertContains(r, 'href="/accounts/signup/"')

    # checks: signup creates a normal user and logs them in
    def test_signup_creates_a_normal_user_and_logs_them_in(self):
        r = self.client.post("/accounts/signup/", GOOD)
        self.assertRedirects(r, "/")
        user = User.objects.get(username="newfighter")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.id)

    # checks: rejects bad passwords and taken usernames
    def test_rejects_bad_passwords_and_taken_usernames(self):
        User.objects.create_user("taken", password="Another-pass-99")
        bad = [
            {"username": "a1", "password1": "Muay-Thai-2026!", "password2": "Something-else-1"},
            {"username": "a2", "password1": "password", "password2": "password"},
            {"username": "a3", "password1": "12345678901", "password2": "12345678901"},
            {"username": "taken", "password1": "Muay-Thai-2026!", "password2": "Muay-Thai-2026!"},
        ]
        for data in bad:
            with self.subTest(username=data["username"]):
                r = self.client.post("/accounts/signup/", data)
                self.assertEqual(r.status_code, 200)
                self.assertContains(r, "invalid-feedback")
        self.assertEqual(User.objects.count(), 1)

    # checks: logged in users are sent to the map
    def test_logged_in_users_are_sent_to_the_map(self):
        self.client.post("/accounts/signup/", GOOD)
        self.assertRedirects(self.client.get("/accounts/signup/"), "/")

    # checks: new user can rate but not add gyms
    def test_new_user_can_rate_but_not_add_gyms(self):
        gym = Gym.objects.create(name="Test Gym", location=Point(-6.26, 53.34, srid=4326))
        self.client.post("/accounts/signup/", GOOD)
        r = self.client.post("/api/gyms/" + str(gym.id) + "/rate/", {"stars": 5},
                             content_type="application/json")
        self.assertEqual(r.status_code, 200)
        new_gym = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-6.25, 53.35]},
                   "properties": {"name": "Sneaky Gym"}}
        r = self.client.post("/api/gyms/", new_gym, content_type="application/json")
        self.assertEqual(r.status_code, 403)
