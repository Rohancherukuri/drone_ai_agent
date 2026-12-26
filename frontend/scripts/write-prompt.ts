/** Writes the dashboard agent's system prompt from the component library, so the two cannot drift apart. */
import { writeFileSync } from "node:fs";
import { library, promptOptions } from "../src/openui/library";

const target = new URL("../../backend/src/sentinel/agents/dashboard_prompt.txt", import.meta.url);
writeFileSync(target, library.prompt(promptOptions));
console.log(`Wrote ${target.pathname}`);
