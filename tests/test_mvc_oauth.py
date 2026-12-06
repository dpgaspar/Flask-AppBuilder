import copy
from urllib.parse import parse_qs, quote, urlparse

from flask_appbuilder.security.sqla.models import User
from flask_login import current_user
import jwt
from tests.base import FABTestCase


class UserInfoReponseMock:
    def json(self):
        return {
            "id": "1",
            "given_name": "first-name",
            "family_name": "last-name",
            "email": "user1@fab.org",
        }


class OAuthRemoteMock:
    def authorize_access_token(self):
        return {"access_token": "some-key"}

    def get(self, item):
        if item == "userinfo":
            return UserInfoReponseMock()


class MVCOAuthTestCase(FABTestCase):
    def setUp(self):
        from flask import Flask
        from flask_wtf import CSRFProtect
        from flask_appbuilder import AppBuilder
        from flask_appbuilder.utils.legacy import get_sqla_class

        self.app = Flask(__name__)
        self.app.config.from_object("tests.config_oauth")
        self.app.config["WTF_CSRF_ENABLED"] = True

        self.ctx = self.app.app_context()
        self.ctx.push()
        self.csrf = CSRFProtect(self.app)
        SQLA = get_sqla_class()
        self.db = SQLA(self.app)
        self.appbuilder = AppBuilder(self.app, self.db.session)

    def tearDown(self):
        self.cleanup()

    def cleanup(self):
        users = self.db.session.query(User).filter(User.username.ilike("google%")).all()
        for user in users:
            self.db.session.delete(user)
        self.db.session.commit()
        self.ctx.pop()

    def test_oauth_login(self):
        """
        OAuth: Test login
        """
        self.appbuilder.sm.oauth_remotes = {"google": OAuthRemoteMock()}

        raw_state = {}
        state = jwt.encode(raw_state, "random_state", algorithm="HS256")

        with self.app.test_client() as client:
            with client.session_transaction() as session_:
                session_["oauth_state"] = "random_state"
            response = client.get(f"/oauth-authorized/google?state={state}")
            self.assertEqual(current_user.email, "user1@fab.org")
            self.assertEqual(response.location, "/")

    def test_oauth_login_invalid_state(self):
        """
        OAuth: Test login invalid state
        """
        self.appbuilder.sm.oauth_remotes = {"google": OAuthRemoteMock()}

        raw_state = {}
        state = jwt.encode(raw_state, "random_state", algorithm="HS256")
        with self.app.test_client() as client:
            with client.session_transaction() as session:
                session["oauth_state"] = "invalid_state"
            response = client.get(f"/oauth-authorized/google?state={state}")
            self.assertEqual(current_user.is_authenticated, False)
            self.assertEqual(response.location, "/login/")

    def test_oauth_login_unknown_provider(self):
        """
        OAuth: Test login with unknown provider
        """
        self.appbuilder.sm.oauth_remotes = {"google": OAuthRemoteMock()}

        raw_state = {}
        state = jwt.encode(raw_state, "random_state", algorithm="HS256")
        with self.app.test_client() as client:
            with client.session_transaction() as session:
                session["oauth_state"] = "random_state"

        response = client.get(f"/oauth-authorized/unknown_provider?state={state}")
        self.assertEqual(response.location, "/login/")

    def test_oauth_login_next(self):
        """
        OAuth: Test login next
        """
        self.appbuilder.sm.oauth_remotes = {"google": OAuthRemoteMock()}

        raw_state = {"next": ["http://localhost/users/list/"]}
        state = jwt.encode(raw_state, "random_state", algorithm="HS256")
        with self.app.test_client() as client:
            with client.session_transaction() as session:
                session["oauth_state"] = "random_state"
        response = client.get(f"/oauth-authorized/google?state={state}")
        self.assertEqual(response.location, "http://localhost/users/list/")

    def test_oauth_login_next_check(self):
        """
        OAuth: Test login next check
        """
        client = self.app.test_client()

        self.appbuilder.sm.oauth_remotes = {"google": OAuthRemoteMock()}

        raw_state = {"next": ["ftp://sample"]}
        state = jwt.encode(raw_state, "random_state", algorithm="HS256")
        with self.app.test_client() as client:
            with client.session_transaction() as session:
                session["oauth_state"] = "random_state"
        response = client.get(f"/oauth-authorized/google?state={state}")
        self.assertEqual(response.location, "/")

    def test_oauth_whitelist_match(self):
        """
        OAuth: Test that email whitelist allows matching emails
        """
        self.appbuilder.sm.oauth_remotes = {"google": OAuthRemoteMock()}
        self.appbuilder.sm.oauth_whitelists = {"google": ["@fab\\.org"]}

        raw_state = {}
        state = jwt.encode(raw_state, "random_state", algorithm="HS256")

        with self.app.test_client() as client:
            with client.session_transaction() as session_:
                session_["oauth_state"] = "random_state"
            client.get(f"/oauth-authorized/google?state={state}")
            # user1@fab.org should match @fab\.org
            self.assertEqual(current_user.email, "user1@fab.org")

    def test_oauth_whitelist_rejects_domain_suffix(self):
        """
        OAuth: Test that email whitelist rejects emails where the
        whitelisted domain is only a prefix of the actual domain
        """

        class EvilEmailUserInfoMock:
            def json(self):
                return {
                    "id": "2",
                    "given_name": "evil",
                    "family_name": "user",
                    "email": "user@fab.org.evil.com",
                }

        class EvilOAuthRemoteMock(OAuthRemoteMock):
            def get(self, item):
                if item == "userinfo":
                    return EvilEmailUserInfoMock()

        self.appbuilder.sm.oauth_remotes = {"google": EvilOAuthRemoteMock()}
        self.appbuilder.sm.oauth_whitelists = {"google": ["@fab\\.org"]}

        raw_state = {}
        state = jwt.encode(raw_state, "random_state", algorithm="HS256")

        with self.app.test_client() as client:
            with client.session_transaction() as session_:
                session_["oauth_state"] = "random_state"
            response = client.get(f"/oauth-authorized/google?state={state}")
            # user@fab.org.evil.com should NOT match @fab\.org
            self.assertFalse(current_user.is_authenticated)
            self.assertEqual(response.location, "/login/")

    def test_oauth_next_login_param(self):
        """
        OAuth: Test next quoted next_url param
        """
        self.appbuilder.sm.oauth_remotes = {"google": OAuthRemoteMock()}

        next_url = "http://localhost/data?param1=1&param2=2&param3="
        with self.app.test_client() as client:
            # use quote function to reproduce redirect to login
            response = client.get(
                f"/login/?next={quote(next_url)}", follow_redirects=True
            )
            self.assertTrue(quote(next_url) in response.text)


class OAuthOIDCRemoteMock(OAuthRemoteMock):
    def __init__(self, server_metadata=None):
        self.server_metadata = server_metadata or {}

    def authorize_access_token(self):
        return {"access_token": "some-key", "id_token": "some-id-token"}

    def load_server_metadata(self):
        if isinstance(self.server_metadata, Exception):
            raise self.server_metadata
        return self.server_metadata


class MVCOAuthLogoutTestCase(FABTestCase):
    end_session_endpoint = "https://idp.example.com/logout"
    post_logout_redirect_uri = "https://app.example.com/"

    def setUp(self):
        MVCOAuthTestCase.setUp(self)

    def tearDown(self):
        MVCOAuthTestCase.cleanup(self)

    def set_provider_config(self, **kwargs):
        providers = copy.deepcopy(self.app.config["OAUTH_PROVIDERS"])
        providers[0].update(kwargs)
        self.app.config["OAUTH_PROVIDERS"] = providers

    def login(self, client):
        state = jwt.encode({}, "random_state", algorithm="HS256")
        with client.session_transaction() as session_:
            session_["oauth_state"] = "random_state"
        client.get(f"/oauth-authorized/google?state={state}")
        self.assertTrue(current_user.is_authenticated)

    def assert_oauth_session_cleared(self, client):
        with client.session_transaction() as session_:
            self.assertNotIn("oauth", session_)
            self.assertNotIn("oauth_provider", session_)
            self.assertNotIn("oauth_id_token", session_)

    def test_oauth_logout_not_configured(self):
        """
        OAuth: Test logout without rp_logout keeps the usual redirect
        """
        self.appbuilder.sm.oauth_remotes = {"google": OAuthOIDCRemoteMock()}

        with self.app.test_client() as client:
            self.login(client)
            with client.session_transaction() as session_:
                self.assertIn("oauth", session_)
                self.assertNotIn("oauth_id_token", session_)
            response = client.get("/logout/")
            self.assertFalse(current_user.is_authenticated)
            self.assertEqual(response.location, "/")
            self.assert_oauth_session_cleared(client)

    def test_oauth_logout_not_configured_logout_redirect_url(self):
        """
        OAuth: Test logout without rp_logout uses LOGOUT_REDIRECT_URL
        """
        self.app.config["LOGOUT_REDIRECT_URL"] = "/goodbye/"
        self.appbuilder.sm.oauth_remotes = {"google": OAuthOIDCRemoteMock()}

        with self.app.test_client() as client:
            self.login(client)
            response = client.get("/logout/")
            self.assertEqual(response.location, "/goodbye/")

    def test_oauth_logout_rp_logout(self):
        """
        OAuth: Test RP-initiated logout with a configured end session endpoint
        """
        self.set_provider_config(
            rp_logout=True,
            end_session_endpoint=self.end_session_endpoint,
            post_logout_redirect_uri=self.post_logout_redirect_uri,
        )
        self.appbuilder.sm.oauth_remotes = {"google": OAuthOIDCRemoteMock()}

        with self.app.test_client() as client:
            self.login(client)
            with client.session_transaction() as session_:
                self.assertEqual(session_["oauth_id_token"], "some-id-token")
            response = client.get("/logout/")
            self.assertFalse(current_user.is_authenticated)
            self.assert_oauth_session_cleared(client)

        location = urlparse(response.location)
        self.assertEqual(
            f"{location.scheme}://{location.netloc}{location.path}",
            self.end_session_endpoint,
        )
        self.assertEqual(
            parse_qs(location.query),
            {
                "id_token_hint": ["some-id-token"],
                "client_id": ["CLIENT_ID"],
                "post_logout_redirect_uri": [self.post_logout_redirect_uri],
            },
        )

    def test_oauth_logout_rp_logout_discovery(self):
        """
        OAuth: Test RP-initiated logout with the endpoint from server metadata
        """
        self.set_provider_config(rp_logout=True)
        self.appbuilder.sm.oauth_remotes = {
            "google": OAuthOIDCRemoteMock(
                {"end_session_endpoint": "https://idp.example.com/discovered"}
            )
        }

        with self.app.test_client() as client:
            self.login(client)
            response = client.get("/logout/")

        location = urlparse(response.location)
        self.assertEqual(location.netloc, "idp.example.com")
        self.assertEqual(location.path, "/discovered")
        self.assertEqual(parse_qs(location.query)["id_token_hint"], ["some-id-token"])

    def test_oauth_logout_rp_logout_no_endpoint(self):
        """
        OAuth: Test RP-initiated logout falls back when there is no endpoint
        """
        self.set_provider_config(rp_logout=True)
        self.appbuilder.sm.oauth_remotes = {"google": OAuthOIDCRemoteMock()}

        with self.app.test_client() as client:
            self.login(client)
            response = client.get("/logout/")
            self.assertFalse(current_user.is_authenticated)
            self.assertEqual(response.location, "/")
            self.assert_oauth_session_cleared(client)

    def test_oauth_logout_rp_logout_discovery_error(self):
        """
        OAuth: Test RP-initiated logout falls back when discovery fails
        """
        self.set_provider_config(rp_logout=True)
        self.appbuilder.sm.oauth_remotes = {
            "google": OAuthOIDCRemoteMock(ConnectionError("unreachable"))
        }

        with self.app.test_client() as client:
            self.login(client)
            response = client.get("/logout/")
            self.assertFalse(current_user.is_authenticated)
            self.assertEqual(response.location, "/")

    def test_oauth_logout_ignores_request_redirect(self):
        """
        OAuth: Test logout ignores redirect targets supplied on the request
        """
        self.set_provider_config(
            rp_logout=True,
            end_session_endpoint=self.end_session_endpoint,
            post_logout_redirect_uri=self.post_logout_redirect_uri,
        )
        self.appbuilder.sm.oauth_remotes = {"google": OAuthOIDCRemoteMock()}

        with self.app.test_client() as client:
            self.login(client)
            response = client.get(
                "/logout/?next=https://evil.example.com/"
                "&post_logout_redirect_uri=https://evil.example.com/"
            )

        self.assertNotIn("evil.example.com", response.location)
        query = parse_qs(urlparse(response.location).query)
        self.assertEqual(
            query["post_logout_redirect_uri"], [self.post_logout_redirect_uri]
        )

    def test_oauth_logout_without_id_token_hint(self):
        """
        OAuth: Test logout_id_token_hint False keeps the id_token out of the session
        """
        self.set_provider_config(
            rp_logout=True,
            logout_id_token_hint=False,
            end_session_endpoint=self.end_session_endpoint,
        )
        self.appbuilder.sm.oauth_remotes = {"google": OAuthOIDCRemoteMock()}

        with self.app.test_client() as client:
            self.login(client)
            with client.session_transaction() as session_:
                self.assertNotIn("oauth_id_token", session_)
            response = client.get("/logout/")

        self.assertEqual(
            parse_qs(urlparse(response.location).query), {"client_id": ["CLIENT_ID"]}
        )

    def test_oauth_logout_logout_params(self):
        """
        OAuth: Test logout_params are added for non standard providers
        """
        self.set_provider_config(
            rp_logout=True,
            logout_id_token_hint=False,
            end_session_endpoint="https://idp.example.com/logout?tenant=abc",
            logout_params={"logout_uri": "https://app.example.com/"},
        )
        self.appbuilder.sm.oauth_remotes = {"google": OAuthOIDCRemoteMock()}

        with self.app.test_client() as client:
            self.login(client)
            response = client.get("/logout/")

        self.assertEqual(
            parse_qs(urlparse(response.location).query),
            {
                "tenant": ["abc"],
                "client_id": ["CLIENT_ID"],
                "logout_uri": ["https://app.example.com/"],
            },
        )

    def test_oauth_logout_anonymous(self):
        """
        OAuth: Test logout without a session redirects as usual
        """
        self.set_provider_config(
            rp_logout=True, end_session_endpoint=self.end_session_endpoint
        )
        with self.app.test_client() as client:
            response = client.get("/logout/")
        self.assertEqual(response.location, "/")
