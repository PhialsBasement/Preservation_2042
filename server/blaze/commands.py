"""Component, command and notification map for Battlefield 2042.

The ids and names are the client's own, read out of
bf2042_live_image.bin by executing each component's getCommandName
and getNotificationName over every u16. That makes the id space
complete: 8 components, 204 named commands, 56 notifications.

Request and reply types are the other half. The client carries no
table binding a command to its TDF types, so a binding is only
provable where the client builds the request or allocates the reply
at a send site. Those are marked confirmed. The rest are named after
the registry type they correspond to and marked unconfirmed, which
is honest about where the evidence stops.

Notification payload types are all proven: each dispatcher case
constructs its payload in place, and the constructor names the type.
"""
from dataclasses import dataclass
from enum import IntEnum


class Component(IntEnum):
    AUTHENTICATION = 0x0001
    GAME_MANAGER = 0x0004
    REDIRECTOR = 0x0005
    STATS = 0x0007
    UTIL = 0x0009
    MESSAGING = 0x000F
    GAME_REPORTING = 0x001C
    USER_SESSIONS = 0x7802


@dataclass(frozen=True)
class Command:
    name: str
    request: str = ""
    response: str = ""
    confirmed: bool = True


AUTH = "Blaze::Authentication::"
GM = "Blaze::GameManager::"
REDIR = "Blaze::Redirector::"
STATS = "Blaze::Stats::"
UTIL = "Blaze::Util::"
MSG = "Blaze::Messaging::"
GR = "Blaze::GameReporting::"
CORE = "Blaze::"


def _proven(name, request="", response=""):
    return Command(name, request, response, True)


def _named(name, request="", response=""):
    return Command(name, request, response, False)


AUTHENTICATION_COMMANDS = {
    0x00A: _proven("login", AUTH + "LoginRequest", AUTH + "LoginResponse"),
    0x00B: _proven("trustedLogin", AUTH + "TrustedLoginRequest",
                   AUTH + "LoginResponse"),
    0x01D: _named("listUserEntitlements2",
                  AUTH + "ListUserEntitlements2Request",
                  AUTH + "Entitlements"),
    0x01E: _proven("getAccount", "", AUTH + "AccountInfo"),
    0x01F: _named("grantEntitlement", AUTH + "PostEntitlementRequest"),
    0x020: _named("listEntitlements", AUTH + "ListEntitlementsRequest",
                  AUTH + "Entitlements"),
    0x022: _named("getUseCount", AUTH + "GetUseCountRequest",
                  AUTH + "UseCount"),
    0x023: _named("decrementUseCount", AUTH + "DecrementUseCountRequest",
                  AUTH + "DecrementUseCount"),
    0x027: _named("grantEntitlement2", AUTH + "GrantEntitlement2Request",
                  AUTH + "GrantEntitlement2Response"),
    0x02B: _named("modifyEntitlement2", AUTH + "ModifyEntitlement2Request"),
    0x02F: _proven("getPrivacyPolicyContent",
                   AUTH + "GetLegalDocContentRequest",
                   AUTH + "GetLegalDocContentResponse"),
    0x030: _named("listPersonaEntitlements2",
                  AUTH + "ListPersonaEntitlements2Request",
                  AUTH + "Entitlements"),
    0x034: _named("getOptIn", AUTH + "OptInRequest", AUTH + "OptInValue"),
    0x035: _named("enableOptIn", AUTH + "OptInRequest"),
    0x036: _named("disableOptIn", AUTH + "OptInRequest"),
    0x03C: _named("expressLogin", AUTH + "ExpressLoginRequest",
                  AUTH + "LoginResponse"),
    0x046: _proven("logout"),
    0x05A: _named("getPersona", "", AUTH + "GetPersonaResponse"),
    0x064: _named("listPersonas", "", AUTH + "ListPersonasResponse"),
    0x0E6: _named("createWalUserSession"),
    0x0F2: _proven("getEmailOptInSettings",
                   AUTH + "GetEmailOptInSettingsRequest",
                   AUTH + "GetEmailOptInSettingsResponse"),
    0x0F6: _proven("getTermsOfServiceContent",
                   AUTH + "GetLegalDocContentRequest",
                   AUTH + "GetLegalDocContentResponse"),
    0x104: _named("getOriginPersona", AUTH + "GetOriginPersonaRequest",
                  AUTH + "PersonaInfo"),
    0x122: _proven("guestLogin", "", CORE + "SessionInfo"),
    0x136: _proven("updateAccessToken", AUTH + "UpdateAccessTokenRequest",
                   AUTH + "UpdateAccessTokenResponse"),
}

GAME_MANAGER_COMMANDS = {
    0x01: _named("createGame", GM + "CreateGameRequest",
                 GM + "CreateGameResponse"),
    0x02: _proven("destroyGame", GM + "DestroyGameRequest",
                  GM + "DestroyGameResponse"),
    0x03: _named("advanceGameState", GM + "AdvanceGameStateRequest"),
    0x04: _named("setGameSettings", GM + "SetGameSettingsRequest"),
    0x05: _named("setPlayerCapacity", GM + "SetPlayerCapacityRequest"),
    0x06: _named("setPresenceMode", GM + "SetPresenceModeRequest"),
    0x07: _named("setGameAttributes", GM + "SetGameAttributesRequest"),
    0x08: _named("setPlayerAttributes", GM + "SetPlayerAttributesRequest"),
    0x09: _named("joinGame", GM + "JoinGameRequest",
                 GM + "JoinGameResponse"),
    # the reply shape was matched on the wire, not in the binary
    0x0A: _named("createGameTemplate", GM + "CreateGameTemplateRequest",
                 GM + "JoinGameResponse"),
    0x0B: _named("removePlayer", GM + "RemovePlayerRequest"),
    0x0F: _named("finalizeGameCreation", GM + "UpdateGameSessionRequest"),
    0x10: _proven("startMatchmakingScenario",
                  GM + "StartMatchmakingScenarioRequest",
                  GM + "StartMatchmakingScenarioResponse"),
    0x11: _named("cancelMatchmakingScenario",
                 GM + "CancelMatchmakingScenarioRequest"),
    0x12: _named("setPlayerCustomData", GM + "SetPlayerCustomDataRequest"),
    0x13: _named("replayGame", GM + "ReplayGameRequest"),
    0x14: _named("returnDedicatedServerToPool",
                 GM + "ReturnDedicatedServerToPoolRequest"),
    0x15: _named("setDedicatedServerAttributes",
                 GM + "SetDedicatedServerAttributesRequest"),
    0x16: _named("leaveGameByGroup", GM + "RemovePlayerRequest"),
    0x17: _named("migrateGame", GM + "MigrateHostRequest"),
    0x18: _named("updateGameHostMigrationStatus",
                 GM + "UpdateGameHostMigrationStatusRequest"),
    0x19: _named("resetDedicatedServer", GM + "CreateGameRequest",
                 GM + "JoinGameResponse"),
    0x1A: _named("updateGameSession", GM + "UpdateGameSessionRequest"),
    0x1B: _named("banPlayer", GM + "BanPlayerRequest"),
    0x1E: _named("joinGameByUserList", GM + "JoinGameByUserListRequest",
                 GM + "JoinGameResponse"),
    0x1F: _named("removePlayerFromBannedList",
                 GM + "RemovePlayerFromBannedListRequest"),
    0x20: _named("clearBannedList", GM + "BannedListRequest"),
    0x21: _named("getBannedList", GM + "BannedListRequest",
                 GM + "BannedListResponse"),
    0x26: _named("addQueuedPlayerToGame",
                 GM + "AddQueuedPlayerToGameRequest"),
    0x27: _named("updateGameName", GM + "UpdateGameNameRequest"),
    0x28: _named("ejectHost", GM + "EjectHostRequest"),
    0x29: _named("setGameModRegister", GM + "SetGameModRegisterRequest"),
    0x2A: _named("setGameEntryCriteria", GM + "SetGameEntryCriteriaRequest"),
    0x2B: _named("preferredJoinOptOut", GM + "PreferredJoinOptOutRequest"),
    0x2D: _named("createOrJoinGame", GM + "CreateGameRequest",
                 GM + "JoinGameResponse"),
    0x2E: _named("requestPlatformHost", GM + "MigrateHostRequest"),
    0x2F: _named("demoteReservedPlayerToQueue",
                 GM + "DemoteReservedPlayerToQueueRequest"),
    0x32: _named("createPseudoGame", GM + "CreateGameRequest",
                 GM + "CreateGameResponse"),
    0x33: _named("createPseudoGames", GM + "CreatePseudoGamesRequest"),
    0x34: _named("cancelCreatePseudoGames"),
    0x35: _named("destroyAllPseudoGames"),
    0x41: _named("meshEndpointsConnected",
                 GM + "MeshEndpointsConnectedRequest"),
    0x42: _named("meshEndpointsDisconnected",
                 GM + "MeshEndpointsDisconnectedRequest"),
    0x43: _named("meshEndpointsConnectionLost",
                 GM + "MeshEndpointsConnectionLostRequest"),
    0x5A: _named("createTournamentGame", GM + "CreateGameRequest",
                 GM + "CreateTournamentGameResponse"),
    0x5B: _named("cancelTournamentGame", GM + "CancelTournamentGameRequest"),
    0x5C: _named("getTournamentGameStatus",
                 GM + "GetTournamentGameStatusRequest",
                 GM + "GetTournamentGameStatusResult"),
    0x62: _named("getGameBrowserAttributesConfig", "",
                 GM + "GetGameBrowserScenariosAttributesResponse"),
    0x63: _named("getGameListByScenario", GM + "GetGameListScenarioRequest",
                 GM + "GetGameListResponse"),
    0x64: _named("getGameListSnapshot", GM + "GetGameListRequest",
                 GM + "GetGameListResponse"),
    0x65: _named("getGameListSubscription", GM + "GetGameListRequest",
                 GM + "GetGameListResponse"),
    0x66: _named("destroyGameList", GM + "DestroyGameListRequest"),
    0x67: _proven("getFullGameData", GM + "GetFullGameDataRequest",
                  GM + "GetFullGameDataResponse"),
    0x68: _named("getMatchmakingConfig", "",
                 GM + "GetMatchmakingConfigResponse"),
    0x69: _named("getGameDataFromId", GM + "GetGameDataFromIdRequest",
                 GM + "GameBrowserDataList"),
    0x6A: _named("addAdminPlayer", GM + "UpdateAdminListRequest"),
    0x6B: _named("removeAdminPlayer", GM + "UpdateAdminListRequest"),
    0x6C: _named("getScenarioAttributesConfig", "",
                 GM + "GetScenariosAttributesResponse"),
    0x6D: _named("changeGameTeamId", GM + "ChangeTeamIdRequest"),
    0x6E: _named("migrateAdminPlayer", GM + "UpdateAdminListRequest"),
    0x6F: _proven("getUserSetGameListSubscription",
                  GM + "GetUserSetGameListSubscriptionRequest",
                  GM + "GetGameListResponse"),
    0x70: _named("swapPlayers", GM + "SwapPlayersRequest"),
    0x71: _proven("getGameDataByUser", GM + "GetGameDataByUserRequest",
                  GM + "GameBrowserDataList"),
    0x72: _named("getCreateGameTemplateAttributesConfig", "",
                 GM + "GetTemplatesAttributesResponse"),
    0x98: _named("getGameListSnapshotSync", GM + "GetGameListRequest",
                 GM + "GetGameListSyncResponse"),
    0xAB: _named("reportTelemetry", GM + "TelemetryReportRequest"),
    0xB1: _named("updatePrimaryExternalSessionForUser",
                 GM + "UpdateExternalSessionPresenceForUserRequest",
                 GM + "UpdateExternalSessionPresenceForUserResponse"),
    0xC9: _named("updateExternalSessionImage",
                 GM + "UpdateExternalSessionImageRequest"),
    0xCA: _named("updateExternalSessionStatus",
                 GM + "UpdateExternalSessionStatusRequest"),
    0xCE: _named("getTemplatesAndAttributes", "",
                 GM + "GetTemplatesAndAttributesResponse"),
    0xCF: _named("getScenariosAndAttributes", "",
                 GM + "GetScenariosAndAttributesResponse"),
}

REDIRECTOR_COMMANDS = {
    0x01: _named("getServerInstance", REDIR + "ServerInstanceRequest",
                 REDIR + "ServerInstanceInfo"),
    0x09: _named("getCACertificates", REDIR + "CACertificateRequest",
                 REDIR + "CACertificateResponse"),
    0x0A: _named("findCACertificates", REDIR + "CACertificateRequest",
                 REDIR + "CACertificateResponse"),
    0x11: _named("getServerInstanceHttp", REDIR + "ServerInstanceRequest",
                 REDIR + "ServerInstanceInfo"),
}

_LEADERBOARD = STATS + "LeaderboardStatsRequest"
_CENTERED = STATS + "CenteredLeaderboardStatsRequest"
_FILTERED = STATS + "FilteredLeaderboardStatsRequest"
_ROWS = STATS + "LeaderboardStatValues"
_BY_GROUP = STATS + "GetStatsByGroupRequest"
_TREE = STATS + "GetLeaderboardTreeRequest"

STATS_COMMANDS = {
    0x01: _named("getStatDescs", STATS + "GetStatDescsRequest",
                 STATS + "StatDescs"),
    0x02: _named("getStats", STATS + "GetStatsRequest",
                 STATS + "GetStatsResponse"),
    0x03: _named("getStatGroupList", "", STATS + "StatGroupList"),
    0x04: _named("getStatGroup", STATS + "GetStatGroupRequest",
                 STATS + "StatGroupResponse"),
    0x05: _named("getStatsByGroup", _BY_GROUP, STATS + "GetStatsResponse"),
    0x06: _named("getDateRange", STATS + "GetDateRangeRequest",
                 STATS + "DateRange"),
    0x07: _named("getEntityCount", STATS + "GetEntityCountRequest",
                 STATS + "EntityCount"),
    0x0A: _named("getLeaderboardGroup", STATS + "LeaderboardGroupRequest",
                 STATS + "LeaderboardGroupResponse"),
    0x0B: _named("getLeaderboardFolderGroup",
                 STATS + "LeaderboardFolderGroupRequest",
                 STATS + "LeaderboardFolderGroup"),
    0x0C: _named("getLeaderboard", _LEADERBOARD, _ROWS),
    0x0D: _named("getCenteredLeaderboard", _CENTERED, _ROWS),
    0x0E: _named("getFilteredLeaderboard", _FILTERED, _ROWS),
    0x0F: _named("getKeyScopesMap", "", STATS + "KeyScopes"),
    0x10: _named("getStatsByGroupAsync", _BY_GROUP),
    0x11: _named("getLeaderboardTreeAsync", _TREE),
    0x12: _named("getLeaderboardEntityCount",
                 STATS + "LeaderboardEntityCountRequest",
                 STATS + "EntityCount"),
    0x13: _named("getStatCategoryList", "", STATS + "StatCategoryList"),
    0x14: _named("getPeriodIds", "", STATS + "PeriodIds"),
    0x15: _named("getLeaderboardRaw", _LEADERBOARD, _ROWS),
    0x16: _named("getCenteredLeaderboardRaw", _CENTERED, _ROWS),
    0x17: _named("getFilteredLeaderboardRaw", _FILTERED, _ROWS),
    0x18: _named("changeKeyscopeValue", STATS + "KeyScopeChangeRequest"),
    0x19: _named("getEntityRank", _LEADERBOARD,
                 STATS + "GetEntityRankResponse"),
    0xA2: _named("getStatsByGroupAsync2", _BY_GROUP),
    0xAC: _named("getLeaderboardTreeAsync2", _TREE),
    0xD4: _named("getLeaderboardRaw2", _LEADERBOARD, _ROWS),
    0xDE: _named("getCenteredLeaderboardRaw2", _CENTERED, _ROWS),
    0xE8: _named("getFilteredLeaderboardRaw2", _FILTERED, _ROWS),
}

UTIL_COMMANDS = {
    0x01: _proven("fetchClientConfig", UTIL + "FetchClientConfigRequest",
                  UTIL + "FetchConfigResponse"),
    0x02: _proven("ping", "", UTIL + "PingResponse"),
    0x03: _named("setClientData", UTIL + "ClientData"),
    0x04: _named("localizeStrings", UTIL + "LocalizeStringsRequest",
                 UTIL + "LocalizeStringsResponse"),
    0x05: _proven("getTelemetryServer", UTIL + "GetTelemetryServerRequest",
                  UTIL + "GetTelemetryServerResponse"),
    0x06: _named("getTickerServer", "", UTIL + "GetTickerServerResponse"),
    0x07: _proven("preAuth", UTIL + "PreAuthRequest",
                  UTIL + "PreAuthResponse"),
    0x08: _proven("postAuth", UTIL + "PostAuthRequest",
                  UTIL + "PostAuthResponse"),
    0x0A: _named("userSettingsLoad", UTIL + "UserSettingsLoadRequest",
                 UTIL + "UserSettingsResponse"),
    0x0B: _named("userSettingsSave", UTIL + "UserSettingsSaveRequest"),
    0x0C: _named("userSettingsLoadAll", UTIL + "UserSettingsLoadAllRequest",
                 UTIL + "UserSettingsLoadAllResponse"),
    0x0E: _named("deleteUserSettings", UTIL + "DeleteUserSettingsRequest"),
    0x0F: _named("userSettingsLoadMultiple",
                 UTIL + "UserSettingsLoadMultipleRequest",
                 UTIL + "UserSettingsLoadMultipleResponse"),
    0x14: _proven("filterForProfanity", UTIL + "UserStringList",
                  UTIL + "FilterUserTextResponse"),
    0x15: _named("fetchQosConfig", "", CORE + "QosConfigInfo"),
    0x16: _proven("setClientMetrics", CORE + "ClientMetrics"),
    0x17: _named("setConnectionState", UTIL + "SetConnectionStateRequest"),
    0x19: _named("getUserOptions", UTIL + "GetUserOptionsRequest",
                 UTIL + "UserOptions"),
    0x1A: _named("setUserOptions", UTIL + "UserOptions"),
    0x1B: _named("suspendUserPing", UTIL + "SuspendUserPingRequest"),
    0x1C: _proven("setClientState", CORE + "ClientState"),
    0x1D: _proven("setClientUserMetrics", CORE + "ClientUserMetrics"),
    0x1E: _named("fetchClientConfigAuthenticated",
                 UTIL + "FetchClientConfigRequest",
                 UTIL + "FetchConfigResponse"),
}

MESSAGING_COMMANDS = {
    0x01: _proven("sendMessage", MSG + "ClientMessage",
                  MSG + "SendMessageResponse"),
    0x02: _proven("fetchMessages", MSG + "FetchMessageRequest",
                  MSG + "FetchMessageResponse"),
    0x03: _named("purgeMessages", MSG + "PurgeMessageRequest",
                 MSG + "PurgeMessageResponse"),
    0x04: _named("touchMessages", MSG + "TouchMessageRequest",
                 MSG + "TouchMessageResponse"),
    0x05: _named("getMessages", MSG + "FetchMessageRequest",
                 MSG + "GetMessagesResponse"),
    0x07: _named("sendGlobalMessage", MSG + "SendGlobalMessageRequest",
                 MSG + "SendGlobalMessageResponse"),
}

_REPORT = GR + "SubmitGameReportRequest"
_VIEW = GR + "GetGameReportViewResponse"

GAME_REPORTING_COMMANDS = {
    0x01: _named("submitGameReport", _REPORT),
    0x02: _named("submitOfflineGameReport", _REPORT),
    0x03: _named("submitGameEvents", GR + "GameEvents"),
    0x04: _named("getGameReportQuery", GR + "GetGameReportQuery",
                 GR + "GameReportQuery"),
    0x05: _named("getGameReportQueriesList", "",
                 GR + "GameReportQueriesList"),
    0x06: _named("getGameReports", GR + "GetGameReports",
                 GR + "GameReportsList"),
    0x07: _named("getGameReportView", GR + "GetGameReportViewRequest", _VIEW),
    0x08: _named("getGameReportViewInfo", GR + "GetGameReportViewInfo",
                 GR + "GameReportViewInfo"),
    0x09: _named("getGameReportViewInfoList", "",
                 GR + "GameReportViewInfosList"),
    0x0A: _named("getGameReportTypes", "", GR + "GetGameReportTypesResponse"),
    0x0B: _named("updateMetric", GR + "UpdateMetricRequest"),
    0x0C: _named("getGameReportColumnInfo", GR + "GetGameReportColumnInfo",
                 GR + "GameReportColumnInfoResponse"),
    0x0D: _named("getGameReportColumnValues", GR + "GameReportColumnValues",
                 GR + "GetGameReportColumnValuesResponse"),
    0x0E: _named("getTournamentGameReportView",
                 GR + "GetTournamentGameReportViewRequest", _VIEW),
    0x64: _named("submitTrustedMidGameReport", _REPORT),
    0x65: _proven("submitTrustedEndGameReport", _REPORT),
}

USER_SESSIONS_COMMANDS = {
    0x01: _named("validateSessionKey", CORE + "ValidateSessionKeyRequest"),
    0x03: _named("fetchExtendedData", CORE + "FetchExtendedDataRequest",
                 CORE + "UserSessionExtendedData"),
    0x05: _named("updateExtendedDataAttribute",
                 CORE + "UpdateExtendedDataAttributeRequest"),
    0x08: _named("updateHardwareFlags", CORE + "UpdateHardwareFlagsRequest"),
    0x0C: _proven("lookupUser", CORE + "UserIdentification",
                  CORE + "UserData"),
    0x0D: _proven("lookupUsers", CORE + "LookupUsersRequest",
                  CORE + "UserDataResponse"),
    0x0E: _named("lookupUsersByPrefix", CORE + "LookupUsersByPrefixRequest",
                 CORE + "UserDataResponse"),
    0x0F: _named("lookupUsersIdentification", CORE + "LookupUsersRequest",
                 CORE + "LookupUsersResponse"),
    0x14: _named("updateNetworkInfo", CORE + "UpdateNetworkInfoRequest"),
    0x17: _named("lookupUserGeoIPData", CORE + "GetUserGeoIpDataRequest",
                 CORE + "GeoLocationData"),
    0x18: _named("overrideUserGeoIPData", CORE + "GeoLocationData"),
    0x19: _named("updateUserSessionClientData",
                 CORE + "UpdateUserSessionClientDataRequest"),
    0x1A: _named("setUserInfoAttribute", CORE + "SetUserInfoAttributeRequest"),
    0x1B: _named("resetUserGeoIPData", CORE + "ResetUserGeoIPDataRequest"),
    0x20: _named("lookupUserSessionId", CORE + "LookupUserSessionIdRequest",
                 CORE + "LookupUserSessionIdResponse"),
    0x21: _named("fetchLastLocaleUsedAndAuthError",
                 CORE + "FetchLastLocaleUsedAndAuthErrorRequest",
                 CORE + "FetchLastLocaleUsedAndAuthErrorResponse"),
    0x22: _named("fetchUserFirstLastAuthTime",
                 CORE + "FetchUserFirstLastAuthTimeRequest",
                 CORE + "FetchUserFirstLastAuthTimeResponse"),
    0x25: _named("setUserGeoOptIn", CORE + "OptInRequest"),
    0x29: _named("enableUserAuditLogging",
                 CORE + "EnableUserAuditLoggingRequest"),
    0x2A: _named("disableUserAuditLogging",
                 CORE + "DisableUserAuditLoggingRequest"),
    0x2D: _named("getUniqueDeviceId", "", CORE + "GetUniqueDeviceIdResponse"),
    0x2F: _named("lookupUsersByPrefixMultiNamespace",
                 CORE + "LookupUsersByPrefixMultiNamespaceRequest",
                 CORE + "UserDataResponse"),
    0x30: _named("lookupUsersByPersonaNameMultiNamespace",
                 CORE + "LookupUsersByPersonaNameMultiNamespaceRequest",
                 CORE + "UserDataResponse"),
    0x31: _named("lookupUsersByPersonaNamesMultiNamespace",
                 CORE + "LookupUsersByPersonaNamesMultiNamespaceRequest",
                 CORE + "UserDataResponse"),
    0x32: _named("lookupUsersByPersonaNames",
                 CORE + "LookupUsersByPersonaNamesRequest",
                 CORE + "UserDataResponse"),
    0x36: _named("forceOwnSessionLogout",
                 CORE + "ForceOwnSessionLogoutRequest"),
    0x37: _named("updateLocalUserGroup", CORE + "UpdateLocalUserGroupRequest",
                 CORE + "UpdateLocalUserGroupResponse"),
    0x3A: _named("getQosPingSites", "", CORE + "QosPingSitesResponse"),
    0x3C: _proven("setUserCrossPlatformOptIn", CORE + "OptInRequest"),
    0x3D: _proven("lookupUsersCrossPlatform",
                  CORE + "LookupUsersCrossPlatformRequest",
                  CORE + "UserDataResponse"),
    0x3E: _named("getDeviceLocality", "", CORE + "GetDeviceLocalityResponse"),
}

# command ids the client's dense tables reserve with no name
UNNAMED = {
    Component.UTIL: (0x09, 0x0D, 0x10, 0x11, 0x12, 0x13, 0x18),
    Component.MESSAGING: (0x06,),
}

_BY_COMPONENT = {
    Component.AUTHENTICATION: AUTHENTICATION_COMMANDS,
    Component.GAME_MANAGER: GAME_MANAGER_COMMANDS,
    Component.REDIRECTOR: REDIRECTOR_COMMANDS,
    Component.STATS: STATS_COMMANDS,
    Component.UTIL: UTIL_COMMANDS,
    Component.MESSAGING: MESSAGING_COMMANDS,
    Component.GAME_REPORTING: GAME_REPORTING_COMMANDS,
    Component.USER_SESSIONS: USER_SESSIONS_COMMANDS,
}

COMMANDS = {(component, command): entry
            for component, table in _BY_COMPONENT.items()
            for command, entry in table.items()}


NOTIFICATIONS = {
    (Component.GAME_MANAGER, 0x03):
        GM + "NotifyMatchmakingScenarioPseudoSuccess",
    # named NotifyMatchmakingFailed, carries NotifyMatchmakingFinished
    (Component.GAME_MANAGER, 0x0A): GM + "NotifyMatchmakingFinished",
    (Component.GAME_MANAGER, 0x0B):
        GM + "NotifyMatchmakingSessionConnectionValidated",
    (Component.GAME_MANAGER, 0x0C): GM + "NotifyMatchmakingAsyncStatus",
    (Component.GAME_MANAGER, 0x0D): GM + "NotifyMatchmakingPseudoSuccess",
    (Component.GAME_MANAGER, 0x0E): GM + "NotifyRemoteMatchmakingStarted",
    (Component.GAME_MANAGER, 0x0F): GM + "NotifyRemoteMatchmakingEnded",
    (Component.GAME_MANAGER, 0x10): GM + "NotifyGameRemoved",
    (Component.GAME_MANAGER, 0x14): GM + "NotifyGameSetup",
    (Component.GAME_MANAGER, 0x15): GM + "NotifyPlayerJoining",
    # NotifyJoiningPlayerInitiateConnections, same payload as 0x14
    (Component.GAME_MANAGER, 0x16): GM + "NotifyGameSetup",
    (Component.GAME_MANAGER, 0x17): GM + "NotifyPlayerJoining",
    (Component.GAME_MANAGER, 0x18): GM + "NotifyPlayerJoining",
    (Component.GAME_MANAGER, 0x19): GM + "NotifyPlayerJoining",
    (Component.GAME_MANAGER, 0x1A): GM + "NotifyPlayerJoining",
    (Component.GAME_MANAGER, 0x1E): GM + "NotifyPlayerJoinCompleted",
    (Component.GAME_MANAGER, 0x28): GM + "NotifyPlayerRemoved",
    (Component.GAME_MANAGER, 0x29): GM + "NotifyRemoteJoinFailed",
    (Component.GAME_MANAGER, 0x3C): GM + "NotifyHostMigrationFinished",
    (Component.GAME_MANAGER, 0x46): GM + "NotifyHostMigrationStart",
    (Component.GAME_MANAGER, 0x47): GM + "NotifyPlatformHostInitialized",
    (Component.GAME_MANAGER, 0x50): GM + "NotifyGameAttribChange",
    (Component.GAME_MANAGER, 0x51): GM + "NotifyDedicatedServerAttribChange",
    (Component.GAME_MANAGER, 0x5A): GM + "NotifyPlayerAttribChange",
    (Component.GAME_MANAGER, 0x5F): GM + "NotifyPlayerCustomDataChange",
    (Component.GAME_MANAGER, 0x64): GM + "NotifyGameStateChange",
    (Component.GAME_MANAGER, 0x6E): GM + "NotifyGameSettingsChange",
    (Component.GAME_MANAGER, 0x6F): GM + "NotifyGameCapacityChange",
    (Component.GAME_MANAGER, 0x70): GM + "NotifyGameReset",
    (Component.GAME_MANAGER, 0x71): GM + "NotifyGameReportingIdChange",
    (Component.GAME_MANAGER, 0x72): GM + "GameSessionUpdatedNotification",
    (Component.GAME_MANAGER, 0x73): GM + "GameSessionUpdatedNotification",
    (Component.GAME_MANAGER, 0x74): GM + "NotifyGamePlayerStateChange",
    (Component.GAME_MANAGER, 0x75):
        GM + "NotifyGamePlayerTeamRoleSlotChange",
    (Component.GAME_MANAGER, 0x76): GM + "NotifyGameTeamIdChange",
    (Component.GAME_MANAGER, 0x77): GM + "NotifyProcessQueue",
    (Component.GAME_MANAGER, 0x78): GM + "NotifyPresenceModeChanged",
    (Component.GAME_MANAGER, 0x79): GM + "NotifyQueueChanged",
    (Component.GAME_MANAGER, 0x7B): GM + "NotifyGameModRegisterChanged",
    (Component.GAME_MANAGER, 0x7C): GM + "NotifyGameEntryCriteriaChanged",
    (Component.GAME_MANAGER, 0x7D):
        GM + "NotifyMatchmakingReservedExternalPlayers",
    (Component.GAME_MANAGER, 0x87): GM + "NotifyHostedConnectivityAvailable",
    (Component.GAME_MANAGER, 0xC9): GM + "NotifyGameListUpdate",
    (Component.GAME_MANAGER, 0xCA): GM + "NotifyAdminListChange",
    (Component.GAME_MANAGER, 0xE6): GM + "NotifyGameNameChange",
    (Component.USER_SESSIONS, 0x01): CORE + "UserSessionExtendedDataUpdate",
    (Component.USER_SESSIONS, 0x02): CORE + "NotifyUserAdded",
    (Component.USER_SESSIONS, 0x03): CORE + "NotifyUserRemoved",
    (Component.USER_SESSIONS, 0x05): CORE + "UserStatus",
    (Component.USER_SESSIONS, 0x08): CORE + "UserSessionLoginInfo",
    (Component.USER_SESSIONS, 0x09): CORE + "UserSessionLogoutInfo",
    (Component.USER_SESSIONS, 0x0B): CORE + "QosConfigInfo",
    (Component.STATS, 0x32): STATS + "KeyScopedStatValues",
    (Component.STATS, 0x33): STATS + "LeaderboardTreeNodes",
    (Component.MESSAGING, 0x01): MSG + "ServerMessage",
    (Component.GAME_REPORTING, 0x72): GR + "ResultNotification",
}


# what Glacier's client adds to the surface above. the names
# are ours; the shapes are its capture's
GLACIER_COMMANDS = {
    (Component.GAME_MANAGER, 0xD1): _named(
        "getExternalGameId", GM + "GetExternalGameIdRequest",
        GM + "GetExternalGameIdResponse"),
}

GLACIER_NOTIFICATIONS = {
    (Component.GAME_MANAGER, 0x91): GM + "NotifyExternalGameId",
}


def _glacier() -> bool:
    from ..title import GLACIER, current
    return current() is GLACIER


def command(component: int, command_id: int):
    """The command entry the title being served knows by this key."""
    key = (component, command_id)
    if _glacier() and key in GLACIER_COMMANDS:
        return GLACIER_COMMANDS[key]
    return COMMANDS.get(key)


def notification_name(component: int, command_id: int) -> str:
    key = (component, command_id)
    if _glacier() and key in GLACIER_NOTIFICATIONS:
        return GLACIER_NOTIFICATIONS[key]
    return NOTIFICATIONS.get(key, "")


def _entry(component, command_id):
    return command(component, command_id)


def request_type(component: int, command_id: int) -> str:
    entry = _entry(component, command_id)
    return entry.request if entry else ""


def response_type(component: int, command_id: int) -> str:
    entry = _entry(component, command_id)
    return entry.response if entry else ""


def notification_type(component: int, command_id: int) -> str:
    return notification_name(component, command_id)
