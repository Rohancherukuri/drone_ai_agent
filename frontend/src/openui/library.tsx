/** The only components a generated dashboard may use. The model's prompt is written from this file. */
import { createLibrary, defineComponent, type PromptOptions } from "@openuidev/react-lang";
import { z } from "zod/v4";
import { Bars, DataTable, Line } from "./charts";

const rows = z.array(z.record(z.string(), z.any())).describe("Rows from a Query, e.g. data.rows");

const Stat = defineComponent({
  name: "Stat", description: "One number with its label", props: z.object({ label: z.string(), value: z.union([z.string(), z.number()]) }),
  component: ({ props }) => <div className="stat"><b>{props.value}</b><span>{props.label}</span></div>,
});
const BarChart = defineComponent({
  name: "BarChart", description: "Compares amounts across categories", props: z.object({ title: z.string(), rows, labelKey: z.string(), valueKey: z.string() }),
  component: ({ props }) => <Bars title={props.title} rows={props.rows ?? []} label={props.labelKey} value={props.valueKey} />,
});
const LineChart = defineComponent({
  name: "LineChart", description: "Shows how one number changes over time", props: z.object({ title: z.string(), rows, labelKey: z.string(), valueKey: z.string() }),
  component: ({ props }) => <Line title={props.title} rows={props.rows ?? []} label={props.labelKey} value={props.valueKey} />,
});
const Table = defineComponent({
  name: "Table", description: "Lists rows with the chosen columns", props: z.object({ title: z.string(), rows, columns: z.array(z.string()) }),
  component: ({ props }) => <figure className="chart"><figcaption>{props.title}</figcaption>{props.rows?.length ? <DataTable rows={props.rows} columns={props.columns ?? []} /> : <p className="quiet">No rows yet.</p>}</figure>,
});
const Row = defineComponent({
  name: "Row", description: "Places two to four stats or charts side by side", props: z.object({ children: z.array(z.union([Stat.ref, BarChart.ref, LineChart.ref, Table.ref])) }),
  component: ({ props, renderNode }) => <div className="dash-row">{renderNode(props.children)}</div>,
});
const Dashboard = defineComponent({
  name: "Dashboard", description: "The page. Title first, then rows, charts and tables from top to bottom",
  props: z.object({ title: z.string(), children: z.array(z.union([Row.ref, Stat.ref, BarChart.ref, LineChart.ref, Table.ref])) }),
  component: ({ props, renderNode }) => <div className="dash"><h2>{props.title}</h2>{renderNode(props.children)}</div>,
});

export const library = createLibrary({ root: "Dashboard", components: [Dashboard, Row, Stat, BarChart, LineChart, Table] });

const type = { type: "string", enum: ["vehicle", "person", "item", "hazard"], description: "Optional filter" };
const table = (...columns: string[]) => ({ type: "object", properties: { rows: { type: "array", items: { type: "object", properties: Object.fromEntries(columns.map((c) => [c, {}])) } } } });
export const TOOLS = [
  { name: "totals", description: "Headline counts", inputSchema: { type: "object", properties: {} }, outputSchema: { type: "object", properties: Object.fromEntries(["frames", "alerts", "open", "serious", "vehicles", "people"].map((k) => [k, { type: "number" }])) } },
  { name: "alerts", description: "Every alert", inputSchema: { type: "object", properties: { severity: { type: "string", enum: ["low", "medium", "high", "critical"] } } }, outputSchema: table("time", "severity", "alert", "place", "status", "recommended") },
  { name: "alerts_by_severity", description: "Alert counts by severity", inputSchema: { type: "object", properties: {} }, outputSchema: table("severity", "count") },
  { name: "alerts_by_zone", description: "Alert counts by place", inputSchema: { type: "object", properties: {} }, outputSchema: table("place", "count") },
  { name: "activity_by_hour", description: "Log entries for each hour of the day", inputSchema: { type: "object", properties: { type } }, outputSchema: table("hour", "count") },
  { name: "activity_by_zone", description: "Log entries by place", inputSchema: { type: "object", properties: { type } }, outputSchema: table("place", "count") },
  { name: "objects", description: "Every object seen, with visits and gate entries", inputSchema: { type: "object", properties: { type } }, outputSchema: table("object", "type", "visits", "entries", "first_seen", "last_seen", "places") },
  { name: "events", description: "The activity log", inputSchema: { type: "object", properties: { type } }, outputSchema: table("time", "entry", "place", "type") },
  { name: "telemetry", description: "Battery, altitude and link over time", inputSchema: { type: "object", properties: {} }, outputSchema: { type: "object", properties: { rows: { type: "array", items: { type: "object", properties: { time: {}, battery: {}, altitude: {}, link: {} } } }, lowest_battery: { type: "number" }, weakest_link: { type: "number" }, highest: { type: "number" } } } },
];

export const promptOptions: PromptOptions = {
  preamble: "You lay out dashboards about one drone security mission. Reply with an OpenUI Lang program only: no prose and no code fence.",
  toolCalls: true, bindings: false, tools: TOOLS,
  additionalRules: ["Every number must come from a Query. Never type a figure yourself.", "Use at most six Query statements.", "Use sentence case for titles.", "Never use Mutation."],
  examples: [`root = Dashboard("Vehicles", [row, table])
objects = Query("objects", {type: "vehicle"}, {rows: []})
row = Row([Stat("Vehicles", @Count(objects.rows)), Stat("Gate entries", @Sum(objects.rows.entries))])
table = Table("Vehicle log", objects.rows, ["object", "visits", "first_seen", "last_seen"])`],
};
