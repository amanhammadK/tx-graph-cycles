import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { processItem } from "./core.js";
const server = new Server({ name: "fincrime-transformer", version: "1.0.0" }, { capabilities: { tools: {} } });
server.setRequestHandler("tools/list", async () => ({
  tools: [{
    name: "detect_fraud",
    description: "Analyze a transaction for fraud risk using velocity checks, amount anomalies, and pattern matching",
    inputSchema: {
      type: "object",
      properties: {
        input: {
          type: "string",
          description: "JSON string with transaction object and optional recentTransactions array"
        },
        params: { type: "object", description: "Optional threshold overrides" }
      },
      required: ["input"]
    }
  }]
}));
server.setRequestHandler("tools/call", async (req) => {
  const { name, arguments: args } = req.params;
  if (name === "detect_fraud") return { content: [{ type: "text", text: JSON.stringify(await processItem(args.input, args.params)) }] };
  throw new Error("Unknown tool: " + name);
});
export { server };
