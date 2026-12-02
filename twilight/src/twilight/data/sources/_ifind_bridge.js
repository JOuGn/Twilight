// iFinD MCP 传输桥：把 ifind-finance-data skill 的 call-node.js 包成一次性子进程入口。
//
// 为什么走 node 子进程而不是在 Python 里重写 HTTPS：
//   1. 令牌只存在 skill 自己的 mcp_config.json，仓库不接触凭据，也不新增 Python 依赖；
//   2. 端点、JSON-RPC 握手、工具白名单由 skill 维护，它升级协议时这里不用跟着改；
//   3. 一次调用一个进程，进程崩了不会污染整轮采集（失败域和 baostock 的"逐票重试"一致）。
//
// 用法：node _ifind_bridge.js <skillDir> <serverType> <toolName>，params 走 stdin（JSON）。
// 输出：skill 返回的结构化结果 JSON 打到 stdout；任何失败写 stderr 并以 exit code 1 结束。
const path = require('path');

async function readStdin() {
    let chunks = '';
    process.stdin.setEncoding('utf8');
    for await (const piece of process.stdin) chunks += piece;
    return chunks;
}

async function main() {
    const [skillDir, serverType, toolName] = process.argv.slice(2);
    if (!skillDir || !serverType || !toolName) {
        throw new Error('usage: _ifind_bridge.js <skillDir> <serverType> <toolName>  (params JSON on stdin)');
    }
    const modPath = path.join(skillDir, 'call-node.js');
    let api;
    try {
        api = require(modPath);
    } catch (err) {
        throw new Error(`无法加载 ${modPath}: ${err.message}`);
    }
    const body = (await readStdin()).trim();
    const params = body ? JSON.parse(body) : {};

    // list_tools 走独立入口，用于权益/工具名漂移时自查（不消耗查询次数）。
    const result = toolName === '__list_tools__'
        ? await api.listTools(serverType)
        : await api.call(serverType, toolName, params);
    process.stdout.write(JSON.stringify(result));
}

main().catch((err) => {
    process.stderr.write(String((err && err.message) || err));
    process.exitCode = 1;
});
