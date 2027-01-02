// Turns every experiences/<name>/index.ts into data/experiences/<name>,
// which is what the backend gives to a match of that name.
import fs from "node:fs";
import path from "node:path";
import ts from "typescript";
import * as tstl from "typescript-to-lua";

const here = import.meta.dirname;
const sources = path.join(here, "experiences");
const target = path.join(here, "..", "data", "experiences");
const report = tstl.createDiagnosticReporter(Boolean(process.stdout.isTTY));
const config = tstl.parseConfigFileWithSystem(path.join(here, "tsconfig.json"));
const types = config.fileNames.filter(name => name.endsWith(".d.ts"));

// The compiler gives every function a first argument for `this`. What a script
// exports is called without, so that is put in here.
const ENTRY = "return ____entry";
const EXPORTS = `local exported = {}
for name, value in pairs(____entry) do
    exported[name] = type(value) == "function"
        and function(...) return value(nil, ...) end or value
end
return exported`;

/** A text made while the match runs, which no player's game would know. */
function isMadeUp(node) {
    return ts.isTemplateExpression(node) || ts.isBinaryExpression(node);
}

/** A function of the game that is handed on, not called. */
function isHandedOn(node, checker) {
    return ts.isPropertyAccessExpression(node) &&
        node.expression.getText() === "mod" &&
        !(ts.isCallExpression(node.parent) && node.parent.expression === node) &&
        checker.getTypeAtLocation(node).getCallSignatures().length > 0;
}

const MADE_UP = "Players only see texts that are in the script as a whole. " +
    'Use mod.Message("Kills: {}", kills) for what changes.';
const HANDED_ON = "The game's functions can only be called. " +
    "Hand on a function that does, such as player => mod.Kill(player).";

function refusal(node, messageText) {
    return {
        category: ts.DiagnosticCategory.Error,
        code: 0,
        file: node.getSourceFile(),
        start: node.getStart(),
        length: node.getWidth(),
        messageText,
    };
}

/** Every text in the source, as players are sent them before the match. */
function collect(node, checker, texts, problems) {
    if (ts.isImportDeclaration(node)) {
        return;
    }
    if (ts.isStringLiteralLike(node)) {
        texts.add(node.text);
    }
    if (ts.isCallExpression(node) && node.arguments.length > 0 &&
        node.expression.getText() === "mod.Message" &&
        isMadeUp(node.arguments[0])) {
        problems.push(refusal(node.arguments[0], MADE_UP));
    }
    if (isHandedOn(node, checker)) {
        problems.push(refusal(node, HANDED_ON));
    }
    ts.forEachChild(node, child => collect(child, checker, texts, problems));
}

function build(name) {
    const entry = path.join(sources, name, "index.ts");
    const program = ts.createProgram([entry, ...types], {
        ...config.options,
        luaBundle: "script.lua",
        luaBundleEntry: entry,
    });
    const problems = [...ts.getPreEmitDiagnostics(program)];
    const texts = new Set();
    for (const file of program.getSourceFiles()) {
        if (!file.isDeclarationFile) {
            collect(file, program.getTypeChecker(), texts, problems);
        }
    }
    let lua = "";
    const made = new tstl.Transpiler().emit({
        program,
        writeFile: (_, text) => { lua = text; },
    });
    problems.push(...made.diagnostics);
    problems.forEach(report);
    if (problems.some(p => p.category === ts.DiagnosticCategory.Error)) {
        return false;
    }
    const folder = path.join(target, name);
    fs.mkdirSync(folder, { recursive: true });
    if (!lua.trimEnd().endsWith(ENTRY)) {
        throw new Error(`${name}: the compiler ends its files another way now`);
    }
    fs.writeFileSync(path.join(folder, "script.lua"),
        lua.trimEnd().slice(0, -ENTRY.length) + EXPORTS + "\n");
    fs.writeFileSync(path.join(folder, "texts.json"),
        JSON.stringify([...texts], null, 4) + "\n");
    console.log(`${name}: ${lua.length} bytes, ${texts.size} texts`);
    return true;
}

config.errors.forEach(report);
const built = fs.readdirSync(sources).map(build);
process.exit(config.errors.length === 0 && built.every(Boolean) ? 0 : 1);
