import { Wait } from "../../lib/wait";

const LAUNCH_HEIGHT_M = 100;
const DELAY_S = 3;
const SHOWN_FOR_S = 8;

/** Greets every human player as they deploy, then throws them into the air. */
export const OnPlayerDeployed: mod.events.OnPlayerDeployed = async player => {
    if (mod.GetSoldierState(player, mod.SoldierStateBool.IsAISoldier)) {
        return;
    }
    mod.DisplayCustomNotificationMessage(
        mod.Message("Hold on tight, {}! Launch in {}", player, DELAY_S),
        mod.CustomMessages.HeaderText,
        SHOWN_FOR_S,
        player,
    );
    await Wait(DELAY_S);
    if (!mod.IsPlayerValid(player)) {
        return;
    }
    const here = mod.GetSoldierState(player, mod.SoldierStateVector.GetPosition);
    const above = mod.CreateVector(
        mod.XComponentOf(here),
        mod.YComponentOf(here) + LAUNCH_HEIGHT_M,
        mod.ZComponentOf(here),
    );
    mod.Teleport(player, above, 0);
    print("launched a player");
};
