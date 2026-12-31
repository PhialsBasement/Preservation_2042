"""Who is calling, and what the client is told about them."""
import uuid

from ... import tokens
from ..schema import account, common

# the namespace Glacier's viaJWT reply names its player in
NAMESPACE_GLACIER = 7


class IdentityService:
    """Resolves the caller and builds the identity replies."""

    def __init__(self, world=None, content=None):
        self.world = world
        self.content = content

    def session_id(self, session) -> str:
        """A stable id for this login, minted once."""
        if not session.session_id:
            session.session_id = str(uuid.uuid4())
        return session.session_id

    def ref(self, session):
        """The PlayerRef every other service echoes back."""
        return common.PlayerRef.build(
            nucleus_id=session.account.nucleus_id,
            persona_id=session.persona.persona_id,
            namespace=common.NAMESPACE_EA,
        )

    def external_ids(self, session):
        platform_id = session.account.platform_account_id
        return common.ExternalIds.build(platform_id=platform_id,
                                        platform_display_id=platform_id)

    def authenticate(self, session, request):
        """Accept the client's auth code and bind it to this session.

        The code is minted by the platform client, so there is
        nothing to verify against; what matters is that the reply
        describes our player rather than the recorded one.
        """
        if request.auth_code:
            session.access_token = request.auth_code
        if request.locale:
            session.account.locale = request.locale.replace("-", "")[:4] \
                or session.account.locale
        platform = account.PlatformInfo.read(request.platform)
        if platform.platform:
            session.account.platform_name = platform.platform
        if request.platform_account_id:
            session.account.platform_account_id = request.platform_account_id
        session.connected = True
        return account.ViaAuthCodeResponse.build(
            session_id=self.session_id(session),
            player=self.ref(session),
            external=self.external_ids(session),
        )

    def authenticate_jwt(self, session, request):
        """Glacier's login: an EA token in, the gateway's token out.

        The gateway token's session id is how every later call,
        which carries it as a bearer, finds this player again.
        """
        key, _name, platform = tokens.account_of(request.token)
        if request.token:
            session.access_token = request.token
        if request.locale:
            session.account.locale = request.locale.replace("-", "")[:4] \
                or session.account.locale
        named = account.PlatformInfo.read(request.platform).platform
        if named or platform:
            session.account.platform_name = named or platform
        if key:
            session.account.platform_account_id = key
        if request.client_version:
            session.client_version = request.client_version
        session.connected = True
        wanted = account.ProductVersion.read(request.product_version).version
        # every build is served, so the one it runs is agreed
        session.protocol_version = wanted
        return account.ViaJwtResponse.build(
            gateway_token=tokens.gateway_token(
                session, self.session_id(session), request.client_version),
            player=common.PlayerRef.build(
                nucleus_id=session.account.nucleus_id,
                persona_id=session.persona.persona_id,
                namespace=NAMESPACE_GLACIER,
            ),
            version=account.VersionOverride.build(
                original=wanted, override=wanted, resolution=1),
            persona_token=tokens.persona_token(session),
            client_version=request.client_version,
        )
