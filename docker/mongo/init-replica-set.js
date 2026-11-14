// Repeatable bootstrap: preserve existing configurations and never force reconfig.
const hosts = ["mongo1:27017", "mongo2:27017", "mongo3:27017"];
const nodes = hosts.map(host => new Mongo(
  `mongodb://${host}/?directConnection=true&serverSelectionTimeoutMS=3000&connectTimeoutMS=3000`
).getDB("admin"));

function checked(result) {
  if (!result.ok) throw new Error(JSON.stringify(result));
  return result;
}

function waitFor(label, check) {
  const deadline = Date.now() + 300000;
  let lastError;
  while (Date.now() < deadline) {
    try {
      const result = check();
      if (result) return result;
    } catch (error) {
      lastError = error;
    }
    sleep(1000);
  }
  throw new Error(`Timed out waiting for ${label}: ${lastError || "not ready"}`);
}

function primary() {
  return nodes.find(node => node.runCommand({hello: 1}).isWritablePrimary);
}

function ready() {
  const node = primary();
  if (!node) return false;
  const config = checked(node.runCommand({replSetGetConfig: 1, commitmentStatus: true}));
  const status = checked(node.runCommand({replSetGetStatus: 1}));
  return config.commitmentStatus && status.members.every(
    member => member.health === 1 && [1, 2].includes(member.state)
  ) && node;
}

let configured = false;
for (const node of nodes) {
  let result;
  try {
    result = node.runCommand({replSetGetConfig: 1});
  } catch (error) {
    if (error.code === 94) continue;
    throw error;
  }
  if (result.ok) {
    if (result.config._id !== "rs0" || result.config.members.some(m => !hosts.includes(m.host))) {
      throw new Error("Unexpected existing replica-set configuration; refusing to replace it");
    }
    configured = true;
  } else if (result.code !== 94) { // NotYetInitialized
    checked(result);
  }
}

if (!configured) {
  // Seed from mongo1, which contains the original imported data.
  checked(nodes[0].runCommand({replSetInitiate: {
    _id: "rs0", members: [{_id: 0, host: hosts[0], priority: 2}]
  }}));
  print("Initialized rs0 from mongo1; existing data retained.");
}

for (const host of hosts) {
  const node = waitFor("primary and synchronized existing members", ready);
  const config = checked(node.runCommand({replSetGetConfig: 1})).config;
  if (config.members.some(member => member.host === host)) continue;
  config.version += 1;
  config.members.push({
    _id: Math.max(...config.members.map(member => member._id)) + 1,
    host, priority: host === hosts[0] ? 2 : 1
  });
  checked(node.runCommand({replSetReconfig: config}));
  print(`Added ${host}; waiting for initial synchronization.`);
}

const node = waitFor("all three replica-set members", ready);
const status = checked(node.runCommand({replSetGetStatus: 1}));
if (status.members.length !== 3) throw new Error("Expected exactly three members");
printjson(status.members.map(member => ({host: member.name, state: member.stateStr})));
print("MongoDB replica set ready; existing data and member roles preserved.");
