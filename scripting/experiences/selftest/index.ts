// Runs the game's actions on bots and logs which ones changed something.
// Needs a match with about 20 bots: `level MAP MODE selftest`.
import { Wait } from "../../lib/wait";

const START_DELAY_S = 2;
const SETTLE_S = 1;
const TELEPORT_UP_M = 60;
/** Bots walk and fall meanwhile, so half of it has to be left. */
const TELEPORT_SEEN_M = TELEPORT_UP_M / 2;
const HURT = 40;
const MAX_HEALTH = 250;
const AMMO = 7;
const TICKETS = 123;
/** What a team may lose while the check waits. */
const TICKETS_LOST = 10;

const Is = mod.SoldierStateBool;
const Has = mod.SoldierStateNumber;
const Slot = mod.InventorySlots;

type Seen = number | boolean | undefined;
interface Check {
    name: string;
    look: (bot: mod.Player) => Seen;
    act: (bot: mod.Player) => void;
    worked: (before: Seen, after: Seen) => boolean;
    /** What has to be done to the bot first. */
    prepare?: (bot: mod.Player) => void;
}

const is = (state: mod.SoldierStateBool) => (bot: mod.Player) => mod.GetSoldierState(bot, state);
const has = (state: mod.SoldierStateNumber) => (bot: mod.Player) => mod.GetSoldierState(bot, state);
const height = (bot: mod.Player) => mod.YComponentOf(mod.GetSoldierState(bot, mod.SoldierStateVector.GetPosition));
const team = (bot: mod.Player) => (mod.Equals(mod.GetTeamId(bot), mod.GetTeamId(1)) ? 1 : 2);
const becomes = (wanted: Seen) => (_: Seen, after: Seen) => after === wanted;
const changes = (before: Seen, after: Seen) => before !== after;
const drops = (before: Seen, after: Seen) => Number(after) < Number(before);
const rises = (before: Seen, after: Seen) => Number(after) > Number(before);

const checks: Check[] = [
    { name: "Kill", look: is(Is.IsAlive), act: bot => mod.Kill(bot), worked: becomes(false) },
    { name: "ForceManDown", look: is(Is.IsManDown), act: bot => mod.ForceManDown(bot), worked: becomes(true) },
    { name: "ForceRevive", prepare: bot => mod.ForceManDown(bot), look: is(Is.IsManDown), act: bot => mod.ForceRevive(bot), worked: becomes(false) },
    { name: "UnspawnPlayer", look: height, act: bot => mod.UnspawnPlayer(bot), worked: becomes(0) },
    { name: "SpawnPlayer", prepare: bot => mod.UnspawnPlayer(bot), look: height, act: bot => mod.SpawnPlayer(bot), worked: changes },
    {
        name: "Teleport", look: height, worked: (before, after) => Number(after) - Number(before) > TELEPORT_SEEN_M,
        act: bot => {
            const here = mod.GetSoldierState(bot, mod.SoldierStateVector.GetPosition);
            mod.Teleport(bot, mod.Add(here, mod.CreateVector(0, TELEPORT_UP_M, 0)), 0);
        },
    },
    { name: "SetTeam", look: team, act: bot => mod.SetTeam(bot, mod.GetTeamId(3 - team(bot))), worked: changes },
    { name: "SetPlayerDamage", look: has(Has.CurrentHealth), act: bot => mod.SetPlayerDamage(bot, HURT), worked: drops },
    { name: "SetHeal", prepare: bot => mod.SetPlayerDamage(bot, HURT), look: has(Has.CurrentHealth), act: bot => mod.SetHeal(bot, HURT), worked: rises },
    { name: "SetPlayerMaxHealth", look: has(Has.MaxHealth), act: bot => mod.SetPlayerMaxHealth(bot, MAX_HEALTH), worked: changes },
    { name: "SetInventoryAmmo", look: bot => mod.GetInventoryAmmo(bot, Slot.PrimaryWeapon), act: bot => mod.SetInventoryAmmo(bot, Slot.PrimaryWeapon, AMMO), worked: becomes(AMMO) },
    { name: "SetInventoryMagazineAmmo", look: bot => mod.GetInventoryMagazineAmmo(bot, Slot.PrimaryWeapon), act: bot => mod.SetInventoryMagazineAmmo(bot, Slot.PrimaryWeapon, AMMO), worked: becomes(AMMO) },
    { name: "ForceSwitchInventory", look: bot => mod.IsInventorySlotActive(bot, Slot.MeleeWeapon), act: bot => mod.ForceSwitchInventory(bot, Slot.MeleeWeapon), worked: becomes(true) },
    { name: "AddSoldierWeapon", look: bot => mod.HasInventory(bot, mod.PrimaryWeapons.P90), act: bot => mod.AddSoldierWeapon(bot, mod.PrimaryWeapons.P90), worked: becomes(true) },
    { name: "RemovePlayerInventoryAtSlot", look: bot => mod.GetInventoryAmmo(bot, Slot.SecondaryWeapon), act: bot => mod.RemovePlayerInventoryAtSlot(bot, Slot.SecondaryWeapon), worked: changes },
    { name: "SetPlayerKit", look: bot => mod.IsUsingKit(bot, mod.SoldierKits.Charlie), act: bot => mod.SetPlayerKit(bot, mod.SoldierKits.Charlie), worked: becomes(true) },
    { name: "EnableAllInputRestrictions", look: has(Has.Speed), act: bot => mod.EnableAllInputRestrictions(bot, true), worked: becomes(0) },
    { name: "SetGamemodeScore (player)", look: bot => mod.GetGamemodeScore(bot), act: bot => mod.SetGamemodeScore(bot, AMMO), worked: becomes(AMMO) },
    { name: "SetGamemodeScore (team)", look: () => mod.GetGamemodeScore(mod.GetTeamId(1)), act: () => mod.SetGamemodeScore(mod.GetTeamId(1), TICKETS), worked: (_, after) => Number(after) <= TICKETS && Number(after) > TICKETS - TICKETS_LOST },
    { name: "SetTargetScore", look: () => mod.GetTargetScore(), act: () => mod.SetTargetScore(mod.GetTargetScore() + 1), worked: rises },
    { name: "SetCapturePointOwner", look: () => owner(flag()), act: () => mod.SetCapturePointOwner(flag(), mod.GetTeamId(2 - (owner(flag()) === 2 ? 1 : 0))), worked: changes },
    { name: "GetCapturePointPosition", look: () => mod.XComponentOf(mod.GetCapturePointPosition(flag())), act: () => undefined, worked: before => before !== 0 },
    { name: "Teleport (vehicle)", look: () => vehicleHeight(parked()), act: () => mod.Teleport(parked(), mod.Add(mod.GetVehicleState(parked(), mod.VehicleStateVector.VehiclePosition), mod.CreateVector(0, TELEPORT_UP_M, 0)), 0), worked: changes },
    { name: "DestroyVehicle", look: () => mod.AllVehicles().length, act: () => mod.DestroyVehicle(parked()), worked: drops },
];

function flag(): mod.CapturePoint {
    return mod.AllCapturePoints()[0];
}

function owner(point: mod.CapturePoint): number {
    return [1, 2].find(number => mod.Equals(mod.GetCurrentOwnerTeamID(point), mod.GetTeamId(number))) ?? 0;
}

function vehicleHeight(vehicle: mod.Vehicle): number {
    return mod.YComponentOf(mod.GetVehicleState(vehicle, mod.VehicleStateVector.VehiclePosition));
}

/** The same empty vehicle each time, or any if all are in use. */
function parked(): mod.Vehicle {
    const all = mod.AllVehicles();
    return all.find(vehicle => !mod.IsVehicleOccupied(vehicle)) ?? all[0];
}

const events = new Map<string, number>();
const counted = (name: string) => () => { events.set(name, (events.get(name) ?? 0) + 1); };
export const OnPlayerDied = counted("OnPlayerDied");
export const OnPlayerDeployed = counted("OnPlayerDeployed");
export const OnPlayerEarnedKill = counted("OnPlayerEarnedKill");
export const OnPlayerDamaged = counted("OnPlayerDamaged");
export const OnMandown = counted("OnMandown");
export const OnRevived = counted("OnRevived");
export const OnPlayerIrreversiblyDead = counted("OnPlayerIrreversiblyDead");
export const OnPlayerEnterVehicle = counted("OnPlayerEnterVehicle");
export const OnPlayerExitVehicle = counted("OnPlayerExitVehicle");
export const OnVehicleSpawned = counted("OnVehicleSpawned");
export const OnVehicleDestroyed = counted("OnVehicleDestroyed");
export const OnCapturePointCaptured = counted("OnCapturePointCaptured");
export const OnCapturePointCapturing = counted("OnCapturePointCapturing");
export const OnPlayerEnterCapturePoint = counted("OnPlayerEnterCapturePoint");
export const OnPlayerExitCapturePoint = counted("OnPlayerExitCapturePoint");
export const OnCapturePointLost = counted("OnCapturePointLost");
export const OnCapturePointNeutralizing = counted("OnCapturePointNeutralizing");

const used: mod.Player[] = [];

function freshBot(): mod.Player | undefined {
    const bot = mod.AllPlayers().find(player =>
        mod.GetSoldierState(player, Is.IsAISoldier) &&
        mod.GetSoldierState(player, Is.IsAlive) &&
        !mod.GetSoldierState(player, Is.IsInVehicle) &&
        height(player) !== 0 && !used.some(other => other === player));
    if (bot) {
        used.push(bot);
    }
    return bot;
}

async function run(check: Check): Promise<string> {
    const bot = freshBot();
    if (!bot) {
        return "SKIPPED, no bot left";
    }
    if (check.prepare) {
        check.prepare(bot);
        await Wait(SETTLE_S);
    }
    const before = check.look(bot);
    check.act(bot);
    await Wait(SETTLE_S);
    const after = check.look(bot);
    return `${check.worked(before, after) ? "works" : "NOTHING"} (${before} -> ${after})`;
}

async function runAll() {
    await Wait(START_DELAY_S);
    print(`lists: ${mod.AllPlayers().length} players, ${mod.AllVehicles().length} vehicles, ` +
        `${mod.AllCapturePoints().length} flags, ${mod.AllMCOMs().length} mcoms, round time ${mod.GetRoundTime()}`);
    for (const check of checks) {
        try {
            print(`check ${check.name}: ${await run(check)}`);
        } catch (problem) {
            print(`check ${check.name}: ERROR ${problem}`);
        }
    }
    print("events: " + [...events].map(([name, count]) => `${name} ${count}`).join(", "));
}

runAll().catch(problem => print("selftest:", problem));
