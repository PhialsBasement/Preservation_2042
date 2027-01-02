// Runs the actions on the first human who deploys, one at a time, and says on
// screen what to look for. What can be read back is logged.
import { Wait } from "../../lib/wait";

const START_DELAY_S = 4;
const READ_S = 3;
const SEEN_S = 4;
const HURT = 40;
const DEADLY = 500;
const MAX_HEALTH = 250;
const USUAL_HEALTH = 100;
const AMMO = 5;
const STEP_ASIDE_M = 8;
const UP_M = 4;
const REDEPLOY_S = 3;
const LONGEST_WAIT_S = 90;

const Is = mod.SoldierStateBool;
const Has = mod.SoldierStateNumber;
const Slot = mod.InventorySlots;
const Input = mod.RestrictedInputs;

interface Step {
    name: string;
    watch: string;
    act: (player: mod.Player) => void;
    /** What to log before and after. */
    look: (player: mod.Player) => unknown[];
    undo?: (player: mod.Player) => void;
}

const health = (player: mod.Player) => [mod.GetSoldierState(player, Has.CurrentHealth), mod.GetSoldierState(player, Has.MaxHealth)];
const ammo = (player: mod.Player) => [
    mod.GetInventoryAmmo(player, Slot.PrimaryWeapon), mod.GetInventoryMagazineAmmo(player, Slot.PrimaryWeapon),
    mod.GetSoldierState(player, Has.CurrentWeaponAmmo), mod.GetSoldierState(player, Has.CurrentWeaponMagazineAmmo),
];
const condition = (player: mod.Player) => ["alive", mod.GetSoldierState(player, Is.IsAlive), "down", mod.GetSoldierState(player, Is.IsManDown)];
const team = (player: mod.Player) => (mod.Equals(mod.GetTeamId(player), mod.GetTeamId(1)) ? 1 : 2);
const active = (slot: mod.InventorySlots) => (player: mod.Player) => [mod.IsInventorySlotActive(player, slot)];

/** Setting the kit that somebody has would change nothing. */
function otherKit(player: mod.Player): mod.SoldierKits {
    return mod.IsUsingKit(player, mod.SoldierKits.Charlie) ? mod.SoldierKits.Bravo : mod.SoldierKits.Charlie;
}

function restrict(player: mod.Player, on: boolean) {
    mod.EnableInputRestriction(player, Input.Jump, on);
    mod.EnableInputRestriction(player, Input.FireWeapon, on);
}

const steps: Step[] = [
    { name: "ForceSwitchInventory", watch: "You should hold your knife", act: p => mod.ForceSwitchInventory(p, Slot.MeleeWeapon), look: active(Slot.MeleeWeapon), undo: p => mod.ForceSwitchInventory(p, Slot.PrimaryWeapon) },
    { name: "SetInventoryAmmo", watch: "Look at the first ammo number", act: p => mod.SetInventoryAmmo(p, Slot.PrimaryWeapon, AMMO), look: ammo },
    { name: "SetInventoryMagazineAmmo", watch: "Look at the second ammo number", act: p => mod.SetInventoryMagazineAmmo(p, Slot.PrimaryWeapon, AMMO), look: ammo },
    { name: "Resupply", watch: "Your ammo should fill up", act: p => mod.Resupply(p, mod.ResupplyTypes.AmmoCrate), look: ammo },
    { name: "SetPlayerDamage", watch: "You should lose 40 health", act: p => mod.SetPlayerDamage(p, HURT), look: health },
    { name: "SetHeal", watch: "You should get it back", act: p => mod.SetHeal(p, HURT), look: health },
    { name: "SetPlayerMaxHealth", watch: "Your health goes to 250 at most", act: p => mod.SetPlayerMaxHealth(p, MAX_HEALTH), look: health, undo: p => mod.SetPlayerMaxHealth(p, USUAL_HEALTH) },
    { name: "EnableInputRestriction", watch: "Try to jump and shoot: you cannot", act: p => restrict(p, true), look: () => [], undo: p => restrict(p, false) },
    {
        name: "EnableAllInputRestrictions", watch: "Try to move: you cannot", act: p => mod.EnableAllInputRestrictions(p, true),
        look: p => [mod.GetSoldierState(p, Has.Speed)], undo: p => mod.EnableAllInputRestrictions(p, false),
    },
    { name: "AddSoldierWeapon", watch: "You should get a P90", act: p => mod.AddSoldierWeapon(p, mod.PrimaryWeapons.P90), look: p => [mod.HasInventory(p, mod.PrimaryWeapons.P90)] },
    { name: "RemovePlayerInventoryAtSlot", watch: "Your sidearm should be gone", act: p => mod.RemovePlayerInventoryAtSlot(p, Slot.SecondaryWeapon), look: p => [mod.GetInventoryAmmo(p, Slot.SecondaryWeapon)] },
    { name: "SpotTarget", watch: "You are spotted for the enemy", act: p => mod.SpotTarget(p, SEEN_S), look: () => [] },
    {
        name: "Teleport", watch: "You move 8 metres", look: p => [mod.XComponentOf(mod.GetSoldierState(p, mod.SoldierStateVector.GetPosition))],
        act: p => mod.Teleport(p, mod.Add(mod.GetSoldierState(p, mod.SoldierStateVector.GetPosition), mod.CreateVector(STEP_ASIDE_M, UP_M, 0)), 0),
    },
    { name: "SetPlayerKit", watch: "Your kit changes", act: p => mod.SetPlayerKit(p, otherKit(p)), look: p => [mod.IsUsingKit(p, mod.SoldierKits.Charlie)] },
    { name: "SetGamemodeScore", watch: "Look at your score on the scoreboard", act: p => mod.SetGamemodeScore(p, AMMO), look: p => [mod.GetGamemodeScore(p)] },
    { name: "ForceManDown", watch: "You go down", act: p => mod.ForceManDown(p), look: condition },
    { name: "ForceRevive", watch: "You get up again", act: p => mod.ForceRevive(p), look: condition },
    { name: "SetTeam", watch: "You change sides, which may kill you", act: p => mod.SetTeam(p, mod.GetTeamId(3 - team(p))), look: p => [team(p)], undo: p => mod.SetTeam(p, mod.GetTeamId(3 - team(p))) },
    { name: "SkipManDown", watch: "You die at once, without going down", act: p => { mod.SkipManDown(p, true); mod.SetPlayerDamage(p, DEADLY); }, look: condition, undo: p => mod.SkipManDown(p, false) },
    { name: "SetRedeployTime", watch: "You die. The timer should say 3 seconds", act: p => { mod.SetRedeployTime(p, REDEPLOY_S); mod.Kill(p); }, look: condition },
    { name: "SpawnPlayer", watch: "You die, and appear without pressing deploy", act: p => { mod.Kill(p); setTimeout(() => mod.SpawnPlayer(p), REDEPLOY_S * 1000); }, look: condition },
];

function show(player: mod.Player, where: mod.CustomMessages, text: string, seconds: number) {
    mod.DisplayCustomNotificationMessage(mod.Message(text), where, seconds, player);
}

async function untilDeployed(player: mod.Player): Promise<boolean> {
    for (let waited = 0; waited < LONGEST_WAIT_S; waited++) {
        if (mod.GetSoldierState(player, Is.IsAlive) && !mod.GetSoldierState(player, Is.IsManDown)) {
            return true;
        }
        await Wait(1);
    }
    return false;
}

async function run(player: mod.Player) {
    await Wait(START_DELAY_S);
    for (const step of steps) {
        // ForceRevive is for somebody who is down
        if (step.name !== "ForceRevive" && !await untilDeployed(player)) {
            print("playertest: nobody deployed again, stopped before", step.name);
            return;
        }
        show(player, mod.CustomMessages.HeaderText, step.name, READ_S + SEEN_S);
        show(player, mod.CustomMessages.MessageText1, step.watch, READ_S + SEEN_S);
        await Wait(READ_S);
        try {
            const before = step.look(player);
            step.act(player);
            await Wait(SEEN_S);
            print(`playertest ${step.name}:`, ...before, "->", ...step.look(player));
            step.undo?.(player);
        } catch (problem) {
            print(`playertest ${step.name}: ERROR`, problem);
        }
    }
    show(player, mod.CustomMessages.HeaderText, "That was all", READ_S);
    print("playertest: done");
}

let started = false;
export const OnPlayerDeployed: mod.events.OnPlayerDeployed = player => {
    if (!started && !mod.GetSoldierState(player, Is.IsAISoldier)) {
        started = true;
        return run(player);
    }
};
