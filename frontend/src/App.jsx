import { useEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  App as AntApp,
  Button,
  Card,
  Col,
  Divider,
  Form,
  Input,
  InputNumber,
  Layout,
  Progress,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Timeline,
  Typography
} from "antd";
import {
  AreaChartOutlined,
  BarChartOutlined,
  CarOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  CloudSyncOutlined,
  ControlOutlined,
  CloseCircleOutlined,
  DashboardOutlined,
  DollarOutlined,
  DownloadOutlined,
  ExperimentOutlined,
  FieldTimeOutlined,
  FireOutlined,
  InfoCircleOutlined,
  LoginOutlined,
  LogoutOutlined,
  LoadingOutlined,
  PlayCircleOutlined,
  PoweroffOutlined,
  ReloadOutlined,
  ThunderboltOutlined,
  ToolOutlined,
  UploadOutlined,
  UserAddOutlined,
  UserOutlined
} from "@ant-design/icons";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";

const { Header, Content } = Layout;
const { Title, Text, Paragraph } = Typography;
const tokenKey = "charging_station_token";
const userKey = "charging_station_user";
let loginParamHandled = false;

const modeMeta = {
  F: { label: "快充", color: "#1677ff", className: "fast" },
  T: { label: "慢充", color: "#0f766e", className: "trickle" },
  B: { label: "批量", color: "#d97706", className: "batch" }
};

function n(value) {
  return Number(value || 0);
}

function fixed(value) {
  return n(value).toFixed(2);
}

function clamp(value) {
  return Math.max(0, Math.min(100, n(value)));
}

function statusColor(status) {
  if (status === "故障" || status === "已取消") return "red";
  if (status === "关闭") return "orange";
  if (status === "正在充电" || status === "已完成") return "green";
  if (status === "充电区排队等待" || status === "正常可用") return "blue";
  return "default";
}

function roleLabel(role) {
  if (role === "admin") return "管理员";
  if (role === "server") return "服务器端";
  return "普通用户";
}

function roleColor(role) {
  if (role === "admin") return "blue";
  if (role === "server") return "purple";
  return "green";
}

function nowText() {
  return new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

function actionButtonProps(busyAction, key, disabled = false) {
  return {
    loading: busyAction === key,
    disabled: disabled || (Boolean(busyAction) && busyAction !== key)
  };
}

function isActiveRequest(req) {
  return Boolean(req && !["已完成", "已取消"].includes(req.status));
}

function isWaitingRequest(req) {
  return req?.status === "等候区排队";
}

function isCancelableRequest(req) {
  return ["等候区排队", "充电区排队等待"].includes(req?.status);
}

function isChargingRequest(req) {
  return req?.status === "正在充电";
}

function prepareInitialAuth() {
  if (loginParamHandled) return;
  loginParamHandled = true;
  const params = new URLSearchParams(window.location.search);
  if (params.get("login") !== "1") return;
  sessionStorage.removeItem(tokenKey);
  sessionStorage.removeItem(userKey);
  params.delete("login");
  const query = params.toString();
  window.history.replaceState(null, "", `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`);
}

function initialToken() {
  prepareInitialAuth();
  return sessionStorage.getItem(tokenKey) || "";
}

function initialUser() {
  prepareInitialAuth();
  try {
    return JSON.parse(sessionStorage.getItem(userKey) || "null");
  } catch {
    sessionStorage.removeItem(userKey);
    return null;
  }
}

async function copyToClipboard(text) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  document.execCommand("copy");
  textarea.remove();
}

export default function App() {
  const { message } = AntApp.useApp();
  const [token, setToken] = useState(initialToken);
  const [currentUser, setCurrentUser] = useState(initialUser);
  const [state, setState] = useState(null);
  const [userStatus, setUserStatus] = useState(null);
  const [userBills, setUserBills] = useState([]);
  const [serverOverview, setServerOverview] = useState(null);
  const [demoEvents, setDemoEvents] = useState([]);
  const [activeTab, setActiveTab] = useState("station");
  const [busyAction, setBusyAction] = useState("");
  const [actionNotice, setActionNotice] = useState(null);

  async function api(method, path, body) {
    const headers = {};
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (token) headers.Authorization = `Bearer ${token}`;
    const res = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body)
    });
    const payload = await res.json();
    if (!payload.ok) {
      const err = new Error(payload.error || "请求失败");
      if (res.status === 401) {
        resetAuthSession("登录状态已失效，请重新登录当前标签页");
        err.authExpired = true;
      }
      throw err;
    }
    return payload.data;
  }

  function resetAuthSession(warningText) {
    setToken("");
    setCurrentUser(null);
    setState(null);
    setUserStatus(null);
    setUserBills([]);
    setServerOverview(null);
    setDemoEvents([]);
    setActiveTab("station");
    sessionStorage.removeItem(tokenKey);
    sessionStorage.removeItem(userKey);
    if (warningText) message.warning(warningText);
  }

  async function refreshState() {
    const data = await api("GET", "/api/state");
    setState(data);
    if (currentUser?.role === "server") {
      const overview = await api("GET", "/api/server/overview");
      setServerOverview(overview);
    }
    if (currentUser?.role === "admin") {
      const events = await api("GET", "/api/demo/events");
      setDemoEvents(events);
    }
    if (currentUser?.role === "user") {
      const status = await api("GET", "/api/user/status");
      const bills = await api("GET", "/api/user/bills");
      setUserStatus(status);
      setUserBills(bills);
    }
  }

  async function safeRefresh() {
    try {
      await refreshState();
    } catch (err) {
      if (err.authExpired) return;
      message.error(err.message);
    }
  }

  useEffect(() => {
    if (!token || !currentUser) return;
    safeRefresh();
    const timer = setInterval(safeRefresh, 5000);
    return () => clearInterval(timer);
  }, [token, currentUser?.role]);

  async function onLogin(values) {
    const actionKey = "auth.login";
    setBusyAction(actionKey);
    setActionNotice({
      status: "loading",
      scope: "auth",
      title: "正在登录系统",
      description: "正在校验账号并加载对应控制台。",
      time: nowText()
    });
    try {
      const data = await apiWithoutToken("POST", "/api/login", values);
      setToken(data.token);
      setCurrentUser(data.user);
      sessionStorage.setItem(tokenKey, data.token);
      sessionStorage.setItem(userKey, JSON.stringify(data.user));
      setActiveTab(data.user.role === "server" ? "server" : "station");
      setActionNotice(null);
      message.success("登录成功");
    } catch (err) {
      if (err.authExpired) {
        setActionNotice(null);
        return;
      }
      setActionNotice({
        status: "error",
        scope: "auth",
        title: "登录失败",
        description: err.message,
        time: nowText()
      });
      message.error(err.message);
    } finally {
      setBusyAction("");
    }
  }

  async function apiWithoutToken(method, path, body) {
    const res = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    });
    const payload = await res.json();
    if (!payload.ok) throw new Error(payload.error || "请求失败");
    return payload.data;
  }

  async function onRegister(values) {
    const actionKey = "auth.register";
    setBusyAction(actionKey);
    setActionNotice({
      status: "loading",
      scope: "auth",
      title: "正在注册普通用户",
      description: "正在创建车辆和用户档案。",
      time: nowText()
    });
    try {
      await apiWithoutToken("POST", "/api/register", values);
      setActionNotice({
        status: "success",
        scope: "auth",
        title: "注册成功",
        description: "普通用户已创建，可以直接登录系统。",
        time: nowText()
      });
      message.success("注册成功，请登录");
    } catch (err) {
      setActionNotice({
        status: "error",
        scope: "auth",
        title: "注册失败",
        description: err.message,
        time: nowText()
      });
      message.error(err.message);
    } finally {
      setBusyAction("");
    }
  }

  async function logout() {
    try {
      if (token) await api("POST", "/api/logout", {});
    } catch {
      // local logout still succeeds if the server session was reset.
    }
    resetAuthSession("");
    message.success("已退出");
  }

  function openLoginTab() {
    const url = new URL(window.location.href);
    url.searchParams.set("login", "1");
    window.open(url.toString(), "_blank", "noopener,noreferrer");
  }

  async function runAction(successText, action, options = {}) {
    const scope = options.scope || activeTab || "global";
    const actionKey = options.key || `${scope}.${successText}`;
    const pendingText = options.pendingText || "正在处理操作";
    const loadingDescription = options.description || "请求已发送，正在等待系统返回并同步最新状态。";
    setBusyAction(actionKey);
    setActionNotice({
      status: "loading",
      scope,
      title: pendingText,
      description: loadingDescription,
      time: nowText()
    });
    message.open({ key: actionKey, type: "loading", content: pendingText, duration: 0 });
    try {
      const result = await action();
      const returnedState = result?.state || (result?.config && result?.piles ? result : null);
      if (returnedState) {
        setState(returnedState);
      }
      if (options.refresh !== false) {
        await refreshState();
      }
      setActionNotice({
        status: "success",
        scope,
        title: successText,
        description: options.doneText || "操作已完成，当前页面数据已同步到最新状态。",
        time: nowText()
      });
      message.success({ key: actionKey, content: successText, duration: 2 });
      return result;
    } catch (err) {
      setActionNotice({
        status: "error",
        scope,
        title: "操作失败",
        description: err.message,
        time: nowText()
      });
      message.error({ key: actionKey, content: err.message, duration: 3 });
    } finally {
      setBusyAction("");
    }
  }

  if (!token || !currentUser) {
    return <AuthScreen busyAction={busyAction} notice={actionNotice} onLogin={onLogin} onRegister={onRegister} onNoticeClose={() => setActionNotice(null)} />;
  }

  const refreshWithFeedback = () => runAction("状态已刷新", async () => {}, {
    key: "station.refresh",
    scope: "station",
    pendingText: "正在刷新站点状态",
    description: "正在同步等候区、充电桩队列、费用和模拟时钟。",
    doneText: "总览数据已刷新，队列、费用和充电桩状态已更新。"
  });

  const tabItems = [
    {
      key: "station",
      label: <span><DashboardOutlined /> 运营总览</span>,
      children: <StationDashboard state={state} role={currentUser.role} refresh={refreshWithFeedback} busyAction={busyAction} />
    },
    ...(currentUser.role === "server" ? [{
      key: "server",
      label: <span><CloudSyncOutlined /> 服务器端</span>,
      children: <ServerConsole overview={serverOverview} />
    }] : []),
    ...(currentUser.role === "user" ? [{
      key: "user",
      label: <span><UserOutlined /> 用户操作台</span>,
      children: (
        <UserConsole
          status={userStatus}
          bills={userBills}
          runAction={runAction}
          api={api}
          busyAction={busyAction}
        />
      )
    }] : []),
    ...(currentUser.role === "admin" ? [{
      key: "admin",
      label: <span><ControlOutlined /> 管理控制台</span>,
      children: (
        <AdminConsole
          state={state}
          runAction={runAction}
          api={api}
          busyAction={busyAction}
        />
      )
    }, {
      key: "demo",
      label: <span><ExperimentOutlined /> 验收演示台</span>,
      children: (
        <DemoConsole
          state={state}
          events={demoEvents}
          runAction={runAction}
          api={api}
          token={token}
          busyAction={busyAction}
        />
      )
    }] : [])
  ];

  return (
    <Layout className="app-shell">
      <Header className="app-header">
        <div className="brand">
          <div className="brand-icon"><ThunderboltOutlined /></div>
          <div>
            <Title level={4}>智能充电桩调度计费系统</Title>
            <Text>React + Ant Design 现场演示控制台</Text>
          </div>
        </div>
        <Space size={12} wrap>
          <div className="clock-pill">
            <ClockCircleOutlined />
            <span>{state?.sim_time || "--:--:--"}</span>
            <Tag color={state?.clock_running ? "green" : "default"}>
              {state?.clock_running ? "运行中" : "暂停"}
            </Tag>
          </div>
          <Tag color={roleColor(currentUser.role)}>{currentUser.username} · {roleLabel(currentUser.role)}</Tag>
          <Button ghost icon={<LoginOutlined />} onClick={openLoginTab}>新标签页登录</Button>
          <Button ghost icon={<LogoutOutlined />} onClick={logout}>退出</Button>
        </Space>
      </Header>
      <Content className="app-content">
        <ActionNotice notice={actionNotice} activeTab={activeTab} onClose={() => setActionNotice(null)} />
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          items={tabItems}
          size="large"
          className="main-tabs"
        />
      </Content>
    </Layout>
  );
}

function ActionNotice({ notice, activeTab, onClose }) {
  if (!notice) return null;
  if (notice.scope && notice.scope !== "global" && notice.scope !== activeTab) return null;
  const type = notice.status === "error" ? "error" : notice.status === "success" ? "success" : "info";
  const icon = {
    loading: <LoadingOutlined spin />,
    success: <CheckCircleOutlined />,
    error: <CloseCircleOutlined />,
    info: <InfoCircleOutlined />
  }[notice.status] || <InfoCircleOutlined />;
  return (
    <Alert
      className={`action-notice ${notice.status}`}
      type={type}
      showIcon
      icon={icon}
      closable={notice.status !== "loading"}
      onClose={onClose}
      message={(
        <Space wrap>
          <Text strong>{notice.title}</Text>
          <Tag>{notice.time}</Tag>
        </Space>
      )}
      description={notice.description}
    />
  );
}

function AuthScreen({ busyAction, notice, onLogin, onRegister, onNoticeClose }) {
  return (
    <Layout className="auth-layout">
      <Content className="auth-content">
        <section className="auth-visual">
          <div className="hero-overlay">
            <Tag color="blue">Smart Charging Station</Tag>
            <Title>把验收流程变成一个可视化调度控制台</Title>
            <Paragraph>
              登录后先看“运营总览”：左侧是等候区，右侧是每个充电桩的车辆队列、正在充电状态、累计电量和费用。
            </Paragraph>
            <div className="hero-kpis">
              <div><strong>2</strong><span>快充桩默认</span></div>
              <div><strong>3</strong><span>慢充桩默认</span></div>
              <div><strong>42</strong><span>验收事件</span></div>
            </div>
          </div>
          <img src="/charging-station-hero.png" alt="EV charging station dashboard visual" />
        </section>

        <section className="auth-panel">
          <ActionNotice notice={notice} activeTab="auth" onClose={onNoticeClose} />
          <Card className="auth-card" title={<Space><LoginOutlined /> 登录系统</Space>}>
            <Alert
              type="info"
              showIcon
              message="管理员默认账号：admin / admin；服务器端账号：server / server"
              description="管理员用于配置参数、执行验收脚本；服务器端用于查看用户信息、排队号、调度、计费、充电桩监控和统计总览；普通用户用于提交充电请求和查看详单。"
            />
            <Row gutter={12}>
              <Col span={12}>
                <Button
                  type="primary"
                  block
                  icon={<ControlOutlined />}
                  onClick={() => onLogin({ username: "admin", password: "admin" })}
                  {...actionButtonProps(busyAction, "auth.login")}
                >
                  管理员一键登录
                </Button>
              </Col>
              <Col span={12}>
                <Button
                  block
                  icon={<CloudSyncOutlined />}
                  onClick={() => onLogin({ username: "server", password: "server" })}
                  {...actionButtonProps(busyAction, "auth.login")}
                >
                  服务器端一键登录
                </Button>
              </Col>
            </Row>
            <Divider plain>或手动输入</Divider>
            <Form layout="vertical" initialValues={{ username: "admin", password: "admin" }} onFinish={onLogin}>
              <Form.Item name="username" label="用户名" rules={[{ required: true, message: "请输入用户名" }]}>
                <Input prefix={<UserOutlined />} />
              </Form.Item>
              <Form.Item name="password" label="密码" rules={[{ required: true, message: "请输入密码" }]}>
                <Input.Password />
              </Form.Item>
              <Button type="primary" htmlType="submit" block icon={<LoginOutlined />} {...actionButtonProps(busyAction, "auth.login")}>登录</Button>
            </Form>
          </Card>

          <Card className="auth-card" title={<Space><UserAddOutlined /> 普通用户注册</Space>}>
            <Form layout="vertical" initialValues={{ battery_capacity: 200 }} onFinish={onRegister}>
              <Row gutter={12}>
                <Col span={12}>
                  <Form.Item name="username" label="用户名" rules={[{ required: true, message: "请输入用户名" }]}>
                    <Input />
                  </Form.Item>
                </Col>
                <Col span={12}>
                  <Form.Item name="password" label="密码" rules={[{ required: true, message: "请输入密码" }]}>
                    <Input.Password />
                  </Form.Item>
                </Col>
              </Row>
              <Row gutter={12}>
                <Col span={12}>
                  <Form.Item name="car_id" label="车辆编号" rules={[{ required: true, message: "请输入车辆编号" }]}>
                    <Input placeholder="例如 V31" />
                  </Form.Item>
                </Col>
                <Col span={12}>
                  <Form.Item name="battery_capacity" label="电池容量" rules={[{ required: true, message: "请输入电池容量" }]}>
                    <InputNumber min={1} step={0.01} addonAfter="度" />
                  </Form.Item>
                </Col>
              </Row>
              <Button htmlType="submit" block icon={<UserAddOutlined />} {...actionButtonProps(busyAction, "auth.register")}>注册普通用户</Button>
            </Form>
          </Card>
        </section>
      </Content>
    </Layout>
  );
}

function StationDashboard({ state, role, refresh, busyAction }) {
  const metrics = useMemo(() => computeMetrics(state), [state]);
  if (!state) return <Card loading />;

  return (
    <Space direction="vertical" size={18} className="full-width">
      <div className="overview-hero">
        <div>
          <Tag color={roleColor(role)}>{roleLabel(role)}视图</Tag>
          <Title level={2}>运营总览</Title>
          <Paragraph>
            这里展示整个充电站的实时状态。看左侧等候区车辆如何进入右侧充电桩队列，费用和电量会随模拟时间变化。
          </Paragraph>
        </div>
        <Space wrap>
          <Button icon={<ReloadOutlined />} onClick={refresh} {...actionButtonProps(busyAction, "station.refresh")}>刷新状态</Button>
          <Tag color="blue" icon={<ExperimentOutlined />}>当前时间 {state.sim_time}</Tag>
        </Space>
      </div>

      <Row gutter={[16, 16]}>
        <Col xs={24} md={12} xl={6}><MetricCard icon={<CarOutlined />} title="等候区车辆" value={metrics.waitingCount} suffix={`/ ${state.config.waiting_area_size}`} percent={metrics.waitingPercent} /></Col>
        <Col xs={24} md={12} xl={6}><MetricCard icon={<ThunderboltOutlined />} title="充电区占用" value={`${metrics.queueCount}/${metrics.totalSlots}`} percent={metrics.utilization} /></Col>
        <Col xs={24} md={12} xl={6}><MetricCard icon={<FireOutlined />} title="正在充电" value={metrics.chargingCount} suffix={`/ ${state.piles.length}`} percent={metrics.chargingPercent} color="#16a34a" /></Col>
        <Col xs={24} md={12} xl={6}><MetricCard icon={<DollarOutlined />} title="累计收入" value={fixed(metrics.totalFee)} suffix="元" percent={Math.min(100, metrics.totalFee / 10)} color="#d97706" /></Col>
      </Row>

      <Row gutter={[16, 16]}>
        <Col xs={24} xl={16}>
          <Card title={<Space><AreaChartOutlined /> 站点示意图</Space>} className="station-card">
            <StationVisual state={state} />
          </Card>
        </Col>
        <Col xs={24} xl={8}>
          <Card title={<Space><BarChartOutlined /> 图形指标</Space>} className="chart-card">
            <DashboardCharts metrics={metrics} state={state} />
          </Card>
        </Col>
      </Row>

      <Card title={<Space><ThunderboltOutlined /> 充电桩完整队列</Space>}>
        <Row gutter={[16, 16]}>
          {state.piles.map((pile) => (
            <Col xs={24} md={12} xl={8} key={pile.id}>
              <PilePanel pile={pile} queueLen={state.config.charging_queue_len} />
            </Col>
          ))}
        </Row>
      </Card>

      <Card title={<Space><CarOutlined /> 等候区队列</Space>}>
        <WaitingList state={state} />
      </Card>
    </Space>
  );
}

function ServerConsole({ overview }) {
  if (!overview) return <Card loading />;
  const queueNumbers = overview.queue_numbers || {};
  const dispatch = overview.dispatch || {};
  const billing = overview.billing || {};
  const piles = overview.monitoring?.piles || [];
  const activeRequests = overview.active_requests || [];
  const reports = overview.reports?.day || [];

  return (
    <Space direction="vertical" size={18} className="full-width">
      <div className="overview-hero">
        <div>
          <Tag color="purple">Server</Tag>
          <Title level={2}>服务器端监控台</Title>
        </div>
        <Space wrap>
          <Tag color={overview.clock_running ? "green" : "default"}>{overview.clock_running ? "模拟时钟运行中" : "模拟时钟暂停"}</Tag>
          <Tag color="blue" icon={<CloudSyncOutlined />}>当前时间 {overview.sim_time}</Tag>
        </Space>
      </div>

      <Row gutter={[16, 16]}>
        <Col xs={24} md={12} xl={6}><MetricCard icon={<UserOutlined />} title="账号总数" value={overview.users?.length || 0} percent={Math.min(100, (overview.users?.length || 0) * 8)} color="#7c3aed" /></Col>
        <Col xs={24} md={12} xl={6}><MetricCard icon={<LoginOutlined />} title="当前会话" value={overview.active_sessions || 0} percent={Math.min(100, (overview.active_sessions || 0) * 20)} color="#0f766e" /></Col>
        <Col xs={24} md={12} xl={6}><MetricCard icon={<CarOutlined />} title="活动请求" value={dispatch.active_request_count || 0} percent={Math.min(100, (dispatch.active_request_count || 0) * 5)} /></Col>
        <Col xs={24} md={12} xl={6}><MetricCard icon={<DollarOutlined />} title="累计收入" value={fixed(billing.total_fee)} suffix="元" percent={Math.min(100, n(billing.total_fee) / 10)} color="#d97706" /></Col>
      </Row>

      <Card title={<Space><CheckCircleOutlined /> 服务器端职责状态</Space>}>
        <Table
          rowKey="name"
          columns={serverFunctionColumns}
          dataSource={overview.server_functions || []}
          pagination={false}
          scroll={{ x: 900 }}
        />
      </Card>

      <Row gutter={[16, 16]}>
        <Col xs={24} xl={12}>
          <Card title={<Space><UserOutlined /> 用户信息维护</Space>}>
            <Table
              rowKey="id"
              columns={serverUserColumns}
              dataSource={overview.users || []}
              pagination={{ pageSize: 6 }}
              scroll={{ x: 760 }}
            />
          </Card>
        </Col>
        <Col xs={24} xl={12}>
          <Card title={<Space><CloudSyncOutlined /> 排队号与调度策略</Space>}>
            <Row gutter={[12, 12]}>
              <Col xs={12} md={6}><Statistic title="快充号" value={queueNumbers.F || 0} prefix="F" /></Col>
              <Col xs={12} md={6}><Statistic title="慢充号" value={queueNumbers.T || 0} prefix="T" /></Col>
              <Col xs={12} md={6}><Statistic title="批量号" value={queueNumbers.B || 0} prefix="B" /></Col>
              <Col xs={12} md={6}><Statistic title="请求总数" value={queueNumbers.request || 0} /></Col>
            </Row>
            <Divider />
            <Space wrap>
              <Tag color="blue">调度模式：{dispatch.dispatch_mode || "-"}</Tag>
              <Tag color="orange">故障策略：{dispatch.fault_strategy || "-"}</Tag>
              <Tag>等候区 {dispatch.waiting_count || 0}</Tag>
              <Tag>批量待装入 {dispatch.batch?.backlog_count || 0}</Tag>
            </Space>
            <Divider />
            <Table
              rowKey="id"
              columns={serverRequestColumns}
              dataSource={activeRequests}
              pagination={{ pageSize: 5 }}
              scroll={{ x: 980 }}
            />
          </Card>
        </Col>
      </Row>

      <Card title={<Space><ThunderboltOutlined /> 充电桩监控</Space>}>
        <Table
          rowKey="id"
          columns={serverPileColumns}
          dataSource={piles}
          pagination={false}
          scroll={{ x: 1100 }}
        />
      </Card>

      <Row gutter={[16, 16]}>
        <Col xs={24} xl={12}>
          <Card title={<Space><DollarOutlined /> 计费</Space>}>
            <Row gutter={[12, 12]}>
              <Col xs={12} md={6}><Statistic title="详单数" value={billing.bill_count || 0} /></Col>
              <Col xs={12} md={6}><Statistic title="累计电量" value={fixed(billing.total_kwh)} suffix="度" /></Col>
              <Col xs={12} md={6}><Statistic title="充电费" value={fixed(billing.total_charge_fee)} suffix="元" /></Col>
              <Col xs={12} md={6}><Statistic title="服务费" value={fixed(billing.total_service_fee)} suffix="元" /></Col>
            </Row>
            <Divider />
            <Table
              rowKey="id"
              columns={billColumns}
              dataSource={billing.recent_bills || []}
              pagination={{ pageSize: 5 }}
              scroll={{ x: 1200 }}
            />
          </Card>
        </Col>
        <Col xs={24} xl={12}>
          <Card title={<Space><BarChartOutlined /> 数据统计</Space>}>
            <Table
              rowKey={(row) => `${row.period}-${row.pile_id}`}
              columns={reportColumns}
              dataSource={reports}
              pagination={{ pageSize: 6 }}
              scroll={{ x: 1000 }}
            />
          </Card>
        </Col>
      </Row>
    </Space>
  );
}

function computeMetrics(state) {
  if (!state) return {};
  const waiting = [...(state.waiting?.F || []), ...(state.waiting?.T || []), ...(state.waiting?.B || [])];
  const queueCount = state.piles.reduce((sum, pile) => sum + pile.queue.length, 0);
  const plannedCount = state.piles.reduce((sum, pile) => sum + (pile.planned_queue?.length || 0), 0);
  const chargingCount = state.piles.reduce((sum, pile) => sum + pile.queue.filter((item) => item.status === "正在充电").length, 0);
  const totalSlots = state.piles.length * state.config.charging_queue_len;
  const totalKwh = state.piles.reduce((sum, pile) => sum + n(pile.stats.kwh), 0);
  const totalFee = state.piles.reduce((sum, pile) => sum + n(pile.stats.total_fee), 0);
  const fastQueue = state.piles.filter((pile) => pile.mode === "F").reduce((sum, pile) => sum + pile.queue.length, 0);
  const trickleQueue = state.piles.filter((pile) => pile.mode === "T").reduce((sum, pile) => sum + pile.queue.length, 0);
  return {
    waiting,
    waitingCount: waiting.length,
    waitingPercent: state.config.waiting_area_size ? waiting.length / state.config.waiting_area_size * 100 : 0,
    queueCount,
    plannedCount,
    chargingCount,
    totalSlots,
    utilization: totalSlots ? queueCount / totalSlots * 100 : 0,
    chargingPercent: state.piles.length ? chargingCount / state.piles.length * 100 : 0,
    totalKwh,
    totalFee,
    fastQueue,
    trickleQueue
  };
}

function MetricCard({ icon, title, value, suffix, percent, color = "#1677ff" }) {
  return (
    <Card className="metric-card">
      <Space align="start" className="metric-head">
        <span className="metric-icon" style={{ color, background: `${color}16` }}>{icon}</span>
        <Statistic title={title} value={value} suffix={suffix} valueStyle={{ color: "#172033", fontWeight: 800 }} />
      </Space>
      <Progress percent={Math.round(clamp(percent))} showInfo={false} strokeColor={color} />
    </Card>
  );
}

function StationVisual({ state }) {
  const waiting = [...(state.waiting?.F || []), ...(state.waiting?.T || []), ...(state.waiting?.B || [])];
  return (
    <div className="station-visual">
      <div className="waiting-zone">
        <div className="zone-title">
          <Text strong>等候区</Text>
          <Tag>{waiting.length}/{state.config.waiting_area_size}</Tag>
        </div>
        <div className="vehicle-lane">
          {waiting.length ? waiting.slice(0, 10).map((item) => <VehicleCard key={item.id} item={item} compact />) : <EmptyLane text="暂无等待车辆" />}
        </div>
      </div>

      <div className="dispatch-arrow">
        <CloudSyncOutlined />
        <span>自动叫号调度</span>
      </div>

      <div className="pile-zone">
        {state.piles.map((pile) => (
          <div key={pile.id} className={`visual-pile ${modeMeta[pile.mode]?.className || ""} ${pile.fault ? "fault" : ""}`}>
            <div className="charger-illustration">
              <div className="charger-body">
                <ThunderboltOutlined />
                <span>{pile.id}</span>
              </div>
              <div className="charger-cable" />
            </div>
            <Tag color={statusColor(pile.status)}>{pile.status}</Tag>
            <div className="mini-queue">
              {pile.queue.length ? pile.queue.map((item, index) => <VehicleCard key={item.id} item={item} active={index === 0 && item.status === "正在充电"} compact />) : <EmptyLane text="空闲" />}
              {pile.planned_queue?.length ? (
                <div className="planned-queue">
                  <Text type="secondary">批量计划队列</Text>
                  {pile.planned_queue.slice(0, 4).map((item) => <VehicleCard key={item.id} item={item} compact />)}
                  {pile.planned_queue.length > 4 ? <Tag>还有 {pile.planned_queue.length - 4} 辆</Tag> : null}
                </div>
              ) : null}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function VehicleCard({ item, active, compact }) {
  const meta = modeMeta[item.mode] || modeMeta.F;
  return (
    <div className={`vehicle-card ${active ? "active" : ""} ${compact ? "compact" : ""}`}>
      <div className="car-shape" style={{ "--car-color": meta.color }}>
        <div className="car-window" />
        <span className="wheel left" />
        <span className="wheel right" />
      </div>
      <div className="vehicle-text">
        <Text strong>{item.car_id}</Text>
        <Text type="secondary">{item.queue_number} · {fixed(item.remaining_kwh)} 度</Text>
      </div>
    </div>
  );
}

function EmptyLane({ text }) {
  return <div className="empty-lane">{text}</div>;
}

function DashboardCharts({ metrics, state }) {
  const pieData = [
    { name: "已占用", value: metrics.queueCount },
    { name: "空位", value: Math.max(0, metrics.totalSlots - metrics.queueCount) }
  ];
  const barData = [
    { name: "快充队列", value: metrics.fastQueue },
    { name: "慢充队列", value: metrics.trickleQueue },
    { name: "详单", value: state.bills.length },
    { name: "收入", value: Math.round(metrics.totalFee) }
  ];
  return (
    <Space direction="vertical" size={18} className="full-width">
      <div className="pie-wrap">
        <ResponsiveContainer width="100%" height={190}>
          <PieChart>
            <Pie data={pieData} innerRadius={54} outerRadius={78} paddingAngle={4} dataKey="value">
              <Cell fill="#1677ff" />
              <Cell fill="#e8edf5" />
            </Pie>
            <Tooltip />
          </PieChart>
        </ResponsiveContainer>
        <div className="pie-center">
          <strong>{Math.round(metrics.utilization)}%</strong>
          <span>车位占用</span>
        </div>
      </div>
      <ResponsiveContainer width="100%" height={190}>
        <BarChart data={barData} margin={{ top: 8, right: 8, left: -24, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="name" fontSize={12} />
          <YAxis fontSize={12} allowDecimals={false} />
          <Tooltip />
          <Bar dataKey="value" radius={[8, 8, 0, 0]} fill="#0f766e" />
        </BarChart>
      </ResponsiveContainer>
    </Space>
  );
}

function PilePanel({ pile, queueLen }) {
  return (
    <div className={`pile-panel ${modeMeta[pile.mode]?.className || ""} ${pile.fault ? "fault" : ""}`}>
      <div className="pile-panel-head">
        <Space>
          <ThunderboltOutlined />
          <Text strong>{pile.id} {pile.mode_label}</Text>
        </Space>
        <Tag color={statusColor(pile.status)}>{pile.status}</Tag>
      </div>
      <Row gutter={8} className="pile-stats">
        <Col span={8}><Statistic title="队列" value={pile.queue_len} suffix={`/${queueLen}`} /></Col>
        <Col span={8}><Statistic title="电量" value={fixed(pile.stats.kwh)} /></Col>
        <Col span={8}><Statistic title="费用" value={fixed(pile.stats.total_fee)} /></Col>
      </Row>
      <Divider />
      <Space direction="vertical" className="full-width">
        {pile.queue.length ? pile.queue.map((item, index) => (
          <div className="queue-row" key={item.id}>
            <VehicleCard item={item} active={index === 0 && item.status === "正在充电"} />
            <Progress percent={Math.round(clamp(item.accumulated_kwh / Math.max(item.requested_kwh, 1) * 100))} size="small" />
            <Text type="secondary">{item.status} · 当前费用 {fixed(item.current_total_fee)} 元</Text>
          </div>
        )) : <EmptyLane text="当前队列为空" />}
        {pile.planned_queue?.length ? (
          <div className="planned-queue">
            <Text strong>批量计划等待</Text>
            {pile.planned_queue.map((item) => (
              <div className="queue-row planned" key={item.id}>
                <VehicleCard item={item} />
                <Text type="secondary">计划进入 {pile.id} · 前车 {item.ahead_count}</Text>
              </div>
            ))}
          </div>
        ) : null}
      </Space>
    </div>
  );
}

function WaitingList({ state }) {
  const waiting = [...(state.waiting?.F || []), ...(state.waiting?.T || []), ...(state.waiting?.B || [])];
  if (!waiting.length) return <Alert type="success" showIcon message="等候区为空" description="新车辆提交请求后会先显示在这里，再被调度到对应充电桩队列。" />;
  return (
    <Row gutter={[12, 12]}>
      {waiting.map((item) => (
        <Col xs={24} md={12} lg={8} xl={6} key={item.id}>
          <div className="waiting-card">
            <VehicleCard item={item} />
            <Space wrap>
              <Tag color={item.mode === "F" ? "blue" : "green"}>{item.mode_label}</Tag>
              <Tag>前车 {item.ahead_count}</Tag>
              <Tag>{fixed(item.requested_kwh)} 度</Tag>
            </Space>
          </div>
        </Col>
      ))}
    </Row>
  );
}

function UserConsole({ status, bills, runAction, api, busyAction }) {
  const action = (key, disabled = false) => actionButtonProps(busyAction, key, disabled);
  const req = status?.request;
  const statusReady = Boolean(status);
  const hasActive = isActiveRequest(req);
  const canSubmit = statusReady && !hasActive;
  const canModify = statusReady && isWaitingRequest(req);
  const canCancel = statusReady && isCancelableRequest(req);
  const canFinish = statusReady && isChargingRequest(req);
  return (
    <Space direction="vertical" size={18} className="full-width">
      <Row gutter={[16, 16]}>
        <Col xs={24} lg={7}>
          <Card title="用户操作顺序">
            <Timeline
              items={[
                { color: "blue", children: "提交快充/慢充请求" },
                { color: "blue", children: "查看排队号和前车数量" },
                { color: "orange", children: "等候区可修改请求" },
                { color: "green", children: "完成后查看详单" }
              ]}
            />
          </Card>
        </Col>
        <Col xs={24} lg={17}>
          <Card title={<Space><CarOutlined /> 我的车辆状态</Space>}>
            <UserStatusPanel status={status} />
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={12}>
          <Card title="提交充电请求">
            <Form layout="vertical" initialValues={{ mode: "F", requested_kwh: 30 }} onFinish={(values) => runAction("充电请求已提交", () => api("POST", "/api/user/request", values), {
              key: "user.request",
              scope: "user",
              pendingText: "正在提交充电请求",
              description: "系统正在生成排队号并尝试将车辆调度到合适的充电桩。",
              doneText: "请求已进入系统，请查看“我的车辆状态”和队列位置。"
            })}>
              <Row gutter={12}>
                <Col span={12}>
                  <Form.Item name="mode" label="充电模式" rules={[{ required: true }]}>
                    <Select disabled={!canSubmit} options={[{ value: "F", label: "快充 F" }, { value: "T", label: "慢充 T" }]} />
                  </Form.Item>
                </Col>
                <Col span={12}>
                  <Form.Item name="requested_kwh" label="请求充电量" rules={[{ required: true }]}>
                    <InputNumber disabled={!canSubmit} min={0.01} step={0.01} addonAfter="度" />
                  </Form.Item>
                </Col>
              </Row>
              <Space wrap>
                <Button type="primary" htmlType="submit" icon={<ThunderboltOutlined />} {...action("user.request", !canSubmit)}>
                  {canSubmit ? "提交请求" : hasActive ? "已有进行中请求" : "状态加载中"}
                </Button>
              </Space>
            </Form>
            <Divider />
            <Form layout="inline" initialValues={{ requested_kwh: 30 }} onFinish={(values) => runAction("批量模式请求已提交", () => api("POST", "/api/user/batch-request", values), {
              key: "user.batchRequest",
              scope: "user",
              pendingText: "正在提交批量模式请求",
              description: "批量模式只指定充电量，系统收满一批后会自动生成最短总完成时长计划。",
              doneText: "批量请求已提交，车辆状态和批量计划位置已刷新。"
            })}>
              <Form.Item name="requested_kwh" label="批量充电量" rules={[{ required: true }]}>
                <InputNumber disabled={!canSubmit} min={0.01} step={0.01} addonAfter="度" />
              </Form.Item>
              <Button htmlType="submit" {...action("user.batchRequest", !canSubmit)}>
                {canSubmit ? "提交批量请求" : hasActive ? "已有进行中请求" : "状态加载中"}
              </Button>
            </Form>
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card title="修改 / 取消 / 结束">
            <Form layout="vertical" onFinish={(values) => {
              const payload = {};
              if (values.mode) payload.mode = values.mode;
              if (values.requested_kwh) payload.requested_kwh = values.requested_kwh;
              return runAction("请求已修改", () => api("PATCH", "/api/user/request", payload), {
                key: "user.modify",
                scope: "user",
                pendingText: "正在修改等候区请求",
                description: "仅等候区请求可修改，系统会重新计算队列信息。",
                doneText: "请求参数已更新，车辆状态已同步。"
              });
            }}>
              <Row gutter={12}>
                <Col span={12}>
                  <Form.Item name="mode" label="新充电模式">
                    <Select disabled={!canModify} allowClear placeholder="保持不变" options={[{ value: "F", label: "快充 F" }, { value: "T", label: "慢充 T" }]} />
                  </Form.Item>
                </Col>
                <Col span={12}>
                  <Form.Item name="requested_kwh" label="新请求充电量">
                    <InputNumber disabled={!canModify} min={0.01} step={0.01} addonAfter="度" />
                  </Form.Item>
                </Col>
              </Row>
              <Space wrap>
                <Button htmlType="submit" {...action("user.modify", !canModify)}>
                  {canModify ? "修改等候区请求" : "仅等候区可修改"}
                </Button>
                {canCancel ? (
                  <Button danger onClick={() => runAction("请求已取消", () => api("POST", "/api/user/cancel", { reason: "用户取消" }), {
                    key: "user.cancel",
                    scope: "user",
                    pendingText: "正在取消当前请求",
                    description: "系统将移除车辆请求并重新整理队列。",
                    doneText: "当前请求已取消，队列状态已刷新。"
                  })} {...action("user.cancel")}>取消当前请求</Button>
                ) : null}
                {canFinish ? (
                  <Button type="primary" onClick={() => runAction("充电已结束", () => api("POST", "/api/user/cancel", { reason: "用户结束" }), {
                    key: "user.finish",
                    scope: "user",
                    pendingText: "正在结束当前充电",
                    description: "系统将结算当前充电记录并生成详单。",
                    doneText: "充电已结束，车辆状态和历史详单已刷新。"
                  })} {...action("user.finish")}>结束正在充电</Button>
                ) : null}
              </Space>
            </Form>
          </Card>
        </Col>
      </Row>

      <Card title="历史详单">
        <Table rowKey="id" columns={billColumns} dataSource={bills || []} scroll={{ x: 1200 }} pagination={{ pageSize: 8 }} />
      </Card>
    </Space>
  );
}

function UserStatusPanel({ status }) {
  const req = status?.request;
  if (!req) {
    return <Alert showIcon type="info" message={`当前状态：${status?.status || "未请求"}`} description="请先提交充电请求，车辆会先进入等候区。" />;
  }
  const percent = req.requested_kwh ? req.accumulated_kwh / req.requested_kwh * 100 : 0;
  return (
    <Space direction="vertical" size={14} className="full-width">
      <Row gutter={[12, 12]}>
        <Col xs={12} md={6}><Statistic title="车辆状态" value={req.status} /></Col>
        <Col xs={12} md={6}><Statistic title="排队号码" value={req.queue_number} /></Col>
        <Col xs={12} md={6}><Statistic title="当前费用" value={fixed(req.current_total_fee)} suffix="元" /></Col>
        <Col xs={12} md={6}><Statistic title="前车数量" value={req.ahead_count} /></Col>
      </Row>
      <Progress percent={Math.round(clamp(percent))} strokeColor={req.mode === "F" ? "#1677ff" : "#0f766e"} />
      <Row gutter={[12, 12]}>
        <Col xs={24} md={8}><Tag color="blue">位置：{req.location}</Tag></Col>
        <Col xs={24} md={8}><Tag>充电桩：{req.pile_id || "-"}</Tag></Col>
        <Col xs={24} md={8}><Tag>预计完成：{req.estimated_finish_time || "-"}</Tag></Col>
      </Row>
    </Space>
  );
}

function AdminConsole({ state, runAction, api, busyAction }) {
  const [configForm] = Form.useForm();
  useEffect(() => {
    if (!state?.config) return;
    configForm.setFieldsValue(adminConfigFormValues(state.config));
  }, [configForm, state?.config]);

  if (!state) return <Card loading />;
  const action = (key) => actionButtonProps(busyAction, key);
  const cfg = state.config;
  return (
    <Space direction="vertical" size={18} className="full-width">
      <Row gutter={[16, 16]}>
        <Col xs={24} lg={7}>
          <Card title="管理员操作顺序">
            <Timeline
              items={[
                { color: "red", children: "重置系统，回到 06:00" },
                { color: "blue", children: "确认调度策略和电价参数" },
                { color: "green", children: "推进模拟时间，观察费用变化" },
                { color: "orange", children: "设置故障/恢复，验证重调度" }
              ]}
            />
            <Tag color={state.idle ? "green" : "orange"}>{state.idle ? "系统空闲，可改关键容量参数" : "系统运行中，关键容量参数受限"}</Tag>
          </Card>
        </Col>
        <Col xs={24} lg={17}>
          <Card title={<Space><FieldTimeOutlined /> 模拟时间控制</Space>}>
            <Space direction="vertical" size={12} className="full-width">
              <Space wrap>
                <Form layout="inline" initialValues={{ time: "06:00" }} onFinish={(values) => runAction("时间已设置", () => api("POST", "/api/admin/time/set", values), {
                  key: "admin.time.set",
                  scope: "admin",
                  pendingText: "正在设置模拟时间",
                  description: "系统将切换模拟时钟并刷新费用、队列和报表状态。",
                  doneText: "模拟时间已切换，队列、费用和报表数据已同步。"
                })}>
                  <Form.Item name="time" label="设置时间"><Input /></Form.Item>
                  <Button htmlType="submit" {...action("admin.time.set")}>设置</Button>
                </Form>
                {state.clock_running ? (
                  <Button icon={<PoweroffOutlined />} onClick={() => runAction("模拟时钟已暂停", () => api("POST", "/api/admin/time/run", { running: false }), {
                    key: "admin.clock.pause",
                    scope: "admin",
                    pendingText: "正在暂停模拟时钟",
                    description: "暂停后队列仍保留，费用不会随真实时间继续增长。",
                    doneText: "模拟时钟已暂停，当前队列和费用状态已固定。"
                  })} {...action("admin.clock.pause")}>暂停</Button>
                ) : (
                  <Button icon={<PlayCircleOutlined />} onClick={() => runAction("模拟时钟已继续", () => api("POST", "/api/admin/time/run", { running: true }), {
                    key: "admin.clock.run",
                    scope: "admin",
                    pendingText: "正在继续模拟时钟",
                    description: "时间推进后充电进度和费用会自动变化。",
                    doneText: "模拟时钟已恢复运行，充电进度会继续随时间更新。"
                  })} {...action("admin.clock.run")}>继续</Button>
                )}
              </Space>
              <Space wrap>
                <Form layout="inline" initialValues={{ minutes: 5 }} onFinish={(values) => runAction("时间已推进", () => api("POST", "/api/admin/time/advance", values), {
                  key: "admin.time.advance",
                  scope: "admin",
                  pendingText: "正在推进模拟时间",
                  description: "系统会即时结算这段时间内的充电进度和费用。",
                  doneText: "模拟时间已推进，充电进度、费用和队列已更新。"
                })}>
                  <Form.Item name="minutes" label="推进分钟"><InputNumber min={0} step={0.1} /></Form.Item>
                  <Button htmlType="submit" {...action("admin.time.advance")}>推进</Button>
                </Form>
                <Form layout="inline" initialValues={{ time: "10:50" }} onFinish={(values) => runAction("已推进到指定时刻", () => api("POST", "/api/admin/time/advance-to", values), {
                  key: "admin.time.advanceTo",
                  scope: "admin",
                  pendingText: "正在推进到指定时刻",
                  description: "系统将一次性计算目标时刻前的调度、充电和费用变化。",
                  doneText: "已推进到指定时刻，相关调度和计费状态已同步。"
                })}>
                  <Form.Item name="time" label="推进到"><Input /></Form.Item>
                  <Button htmlType="submit" {...action("admin.time.advanceTo")}>推进到</Button>
                </Form>
              </Space>
            </Space>
          </Card>
        </Col>
      </Row>

      <Card
        title={<Space><ToolOutlined /> 系统参数配置</Space>}
        extra={
          <Space wrap>
            <Button danger onClick={() => runAction("系统已重置", () => api("POST", "/api/admin/reset", { keep_config: true, start_time: "06:00" }), {
              key: "admin.reset.keepConfig",
              scope: "admin",
              pendingText: "正在重置系统",
              description: "保留当前参数配置，清空队列、详单和演示状态。",
              doneText: "系统已回到初始运行状态，当前配置已保留。"
            })} {...action("admin.reset.keepConfig")}>重置系统</Button>
            <Button danger ghost onClick={() => runAction("系统已恢复默认并重置", () => api("POST", "/api/admin/reset", { keep_config: false, start_time: "06:00" }), {
              key: "admin.reset.default",
              scope: "admin",
              pendingText: "正在恢复默认配置",
              description: "系统将恢复默认参数并清空当前运行数据。",
              doneText: "默认配置已恢复，系统已回到初始状态。"
            })} {...action("admin.reset.default")}>恢复默认并重置</Button>
          </Space>
        }
      >
        <Form form={configForm} layout="vertical" initialValues={adminConfigFormValues(cfg)} onFinish={(values) => {
          const payload = {
            ...values,
            prices: { peak: values.peak, flat: values.flat, valley: values.valley }
          };
          return runAction("参数已保存", () => api("PUT", "/api/admin/config", payload), {
            key: "admin.config.save",
            scope: "admin",
            pendingText: "正在保存系统参数",
            description: "系统会校验容量、功率、电价和调度策略，并刷新当前配置。",
            doneText: "参数已保存，管理控制台和运营总览已同步新配置。"
          });
        }}>
          <Row gutter={12}>
            {[
              ["fast_pile_count", "快充桩数量"],
              ["trickle_pile_count", "慢充桩数量"],
              ["waiting_area_size", "等候区容量 N"],
              ["charging_queue_len", "桩队列长度 M"],
              ["fast_power", "快充功率"],
              ["trickle_power", "慢充功率"],
              ["service_fee_unit", "服务费单价"],
              ["time_speed", "时间倍率"],
              ["peak", "峰时电价"],
              ["flat", "平时电价"],
              ["valley", "谷时电价"]
            ].map(([name, label]) => (
              <Col xs={24} sm={12} lg={6} key={name}>
                <Form.Item name={name} label={label} rules={[{ required: true }]}>
                  <InputNumber min={name.includes("fee") || ["peak", "flat", "valley"].includes(name) ? 0 : 0.1} step={0.01} />
                </Form.Item>
              </Col>
            ))}
            <Col xs={24} sm={12} lg={6}>
              <Form.Item name="fault_strategy" label="故障策略">
                <Select options={[{ value: "priority", label: "优先级调度" }, { value: "time_order", label: "时间顺序调度" }]} />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12} lg={6}>
              <Form.Item name="dispatch_mode" label="调度模式">
                <Select options={[{ value: "normal", label: "普通调度" }, { value: "single", label: "单次扩展调度" }, { value: "batch", label: "批量扩展调度" }]} />
              </Form.Item>
            </Col>
          </Row>
          <Button type="primary" htmlType="submit" {...action("admin.config.save")}>保存参数</Button>
        </Form>
      </Card>

      <Card title={<Space><PoweroffOutlined /> 充电桩操作</Space>}>
        <Row gutter={[12, 12]}>
          {state.piles.map((pile) => (
            <Col xs={24} md={12} xl={8} key={pile.id}>
              <div className={`admin-pile-action ${pile.fault ? "fault" : ""}`}>
                <PilePanel pile={pile} queueLen={state.config.charging_queue_len} />
                <Space wrap>
                  {pile.fault || !pile.enabled ? (
                    <Button onClick={() => runAction(`${pile.id} 已恢复`, () => api("POST", "/api/admin/pile", { pile_id: pile.id, action: "recover" }), {
                      key: `admin.pile.${pile.id}.recover`,
                      scope: "admin",
                      pendingText: `正在恢复 ${pile.id}`,
                      description: "系统会尝试恢复充电桩并补齐可调度队列。",
                      doneText: `${pile.id} 已恢复可用，充电桩状态已刷新。`
                    })} {...action(`admin.pile.${pile.id}.recover`)}>恢复/启动</Button>
                  ) : (
                    <Button danger onClick={() => runAction(`${pile.id} 已设置故障`, () => api("POST", "/api/admin/pile", { pile_id: pile.id, action: "fault" }), {
                      key: `admin.pile.${pile.id}.fault`,
                      scope: "admin",
                      pendingText: `正在关闭 ${pile.id}`,
                      description: "系统会触发故障策略并重新调度受影响车辆。",
                      doneText: `${pile.id} 已设置为故障，队列状态已重算。`
                    })} {...action(`admin.pile.${pile.id}.fault`)}>故障/关闭</Button>
                  )}
                </Space>
              </div>
            </Col>
          ))}
        </Row>
      </Card>

      <ReportCard state={state} api={api} runAction={runAction} busyAction={busyAction} />
    </Space>
  );
}

function ReportCard({ state, api, runAction, busyAction }) {
  const [rows, setRows] = useState(state?.reports || []);
  const [period, setPeriod] = useState("day");
  useEffect(() => setRows(state?.reports || []), [state]);
  const action = (key, disabled = false) => actionButtonProps(busyAction, key, disabled);
  const load = (period, label) => runAction(`报表已切换为${label}`, async () => {
    setRows(await api("GET", `/api/admin/reports?period=${period}`));
    setPeriod(period);
  }, {
    key: `admin.report.${period}`,
    scope: "admin",
    refresh: false,
    pendingText: `正在加载${label}报表`,
    description: "报表会在当前卡片内直接替换，不影响系统运行状态。",
    doneText: `${label}报表已显示在当前卡片。`
  });
  return (
    <Card
      title={<Space><BarChartOutlined /> 运营报表</Space>}
      extra={<Space wrap>
        <Button type={period === "day" ? "primary" : "default"} onClick={() => load("day", "按日")} {...action("admin.report.day")}>按日</Button>
        <Button type={period === "week" ? "primary" : "default"} onClick={() => load("week", "按周")} {...action("admin.report.week")}>按周</Button>
        <Button type={period === "month" ? "primary" : "default"} onClick={() => load("month", "按月")} {...action("admin.report.month")}>按月</Button>
        <Button onClick={() => runAction("报表已复制", () => copyToClipboard(tableText(rows, reportColumns)), {
          key: "admin.report.copy",
          scope: "admin",
          refresh: false,
          pendingText: "正在复制报表",
          description: "报表内容将按制表符格式写入剪贴板。",
          doneText: "报表内容已复制，可直接粘贴到表格或文档。"
        })} {...action("admin.report.copy", !rows.length)}>{rows.length ? "复制报表" : "暂无报表可复制"}</Button>
      </Space>}
    >
      <Table rowKey={(row) => `${row.period}-${row.pile_id}`} columns={reportColumns} dataSource={rows} scroll={{ x: 1000 }} pagination={{ pageSize: 8 }} />
    </Card>
  );
}

function adminConfigFormValues(cfg) {
  return {
    ...cfg,
    peak: cfg?.prices?.peak,
    flat: cfg?.prices?.flat,
    valley: cfg?.prices?.valley
  };
}

function DemoConsole({ state, events, runAction, api, token, busyAction }) {
  const templateInputRef = useRef(null);
  if (!state) return <Card loading />;
  const action = (key, disabled = false) => actionButtonProps(busyAction, key, disabled);
  const snapshots = state.demo?.snapshots || [];
  const executedIndices = new Set(state.demo?.executed_indices || []);
  const executedCount = state.demo?.executed_count ?? executedIndices.size;
  const demoDone = executedCount >= (state.demo?.total || 0);
  const hasSnapshots = snapshots.length > 0;
  const template = state.demo?.template || {};
  const eventOrder = state.config?.event_order || "advance_first";
  const eventFirst = eventOrder === "event_first";
  return (
    <Space direction="vertical" size={18} className="full-width">
      <div className="demo-banner">
        <div>
          <Space wrap>
            <Tag color="purple">Acceptance Script</Tag>
            <Tag color={template.custom ? "green" : "default"}>{template.custom ? "自定义验收表" : "默认验收表"}</Tag>
            <Tag>{template.filename || "作业验收用例.xlsx"}</Tag>
            <Tag color={eventFirst ? "gold" : "blue"}>{eventFirst ? "同刻顺序：命令优先" : "同刻顺序：时间推进优先"}</Tag>
          </Space>
          <Title level={2}>验收演示台</Title>
          <Paragraph>逐条执行当前验收表中的事件，每一步后自动记录快照，支持上传新表、范围执行和同版式 Excel 导出。</Paragraph>
        </div>
        <Progress type="circle" percent={Math.round((executedCount / Math.max(1, state.demo.total)) * 100)} format={() => `${executedCount}/${state.demo.total}`} />
      </div>
      <Card>
        <Space direction="vertical" size={14} className="full-width">
          <Alert
            showIcon
            type={template.custom ? "success" : "info"}
            message={`当前验收表：${template.custom ? "自定义验收表" : "默认验收表"}`}
            description={`${template.filename || "作业验收用例.xlsx"} · 共 ${state.demo?.total || 0} 条事件 · 已执行 ${executedCount} 条`}
          />
          <Space wrap>
          <input
            ref={templateInputRef}
            type="file"
            accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            style={{ display: "none" }}
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (!file) return;
              runAction("验收表已加载", () => uploadAcceptanceTemplate(file, api), {
                key: "demo.uploadTemplate",
                scope: "demo",
                pendingText: "正在解析验收表",
                description: "系统会读取“测试用例”工作表 A/B 列，更新时间线并清空旧验收快照。",
                doneText: "验收表已加载，时间线、事件数量和导出模板已同步。"
              });
            }}
          />
          <Button icon={<UploadOutlined />} onClick={() => templateInputRef.current?.click()} {...action("demo.uploadTemplate")}>
            上传验收表
          </Button>
          {template.custom && (
            <Button onClick={() => runAction("已恢复默认验收表", () => api("POST", "/api/demo/template/default", {}), {
              key: "demo.defaultTemplate",
              scope: "demo",
              pendingText: "正在恢复默认验收表",
              description: "系统会重新加载 files/作业验收用例.xlsx，并清空当前验收进度。",
              doneText: "默认验收表已恢复，时间线和导出模板已同步。"
            })} {...action("demo.defaultTemplate")}>恢复默认验收表</Button>
          )}
          <Button onClick={() => runAction(eventFirst ? "已切回默认同刻顺序" : "已切换为命令优先版本", () => api("PUT", "/api/admin/config", {
            event_order: eventFirst ? "advance_first" : "event_first"
          }), {
            key: "demo.eventOrder",
            scope: "demo",
            pendingText: "正在切换同刻事件顺序",
            description: eventFirst
              ? "默认版本会先推进模拟时间，处理自然完成和自动补位，再执行该时刻事件。"
              : "命令优先版本会在到达指定时刻时先执行验收事件，再处理同一时刻的充满完成和补位。",
            doneText: hasSnapshots
              ? "同刻事件顺序已切换；已有快照不会重算，请重置验收环境后重新运行。"
              : "同刻事件顺序已切换，后续验收事件会按新版本执行。"
          })} {...action("demo.eventOrder")}>
            {eventFirst ? "切回默认版本" : "切换为命令优先版本"}
          </Button>
          <Button danger onClick={() => runAction("验收环境已重置", () => api("POST", "/api/demo/reset", {}), {
            key: "demo.reset",
            scope: "demo",
            pendingText: "正在重置验收环境",
            description: "系统会清空验收快照并回到当前验收表第一条事件前。",
            doneText: "验收环境已重置，事件进度和快照表已刷新。"
          })} {...action("demo.reset")}>重置验收环境</Button>
          <Button type="primary" onClick={() => runAction("已执行下一条事件", () => api("POST", "/api/demo/step", {}), {
            key: "demo.step",
            scope: "demo",
            pendingText: "正在执行下一条验收事件",
            description: "执行完成后会自动记录一条验收快照。",
            doneText: "下一条事件已执行，进度和快照表已同步。"
          })} {...action("demo.step", demoDone)}>{demoDone ? "事件已全部执行" : "执行下一条"}</Button>
          <Button onClick={() => runAction("已执行全部剩余事件", () => api("POST", "/api/demo/run-all", {}), {
            key: "demo.runAll",
            scope: "demo",
            pendingText: "正在执行全部剩余事件",
            description: "系统会连续运行验收脚本并记录所有剩余快照。",
            doneText: "剩余验收事件已执行完成，快照表已更新。"
          })} {...action("demo.runAll", demoDone)}>{demoDone ? "无剩余事件" : "执行全部剩余"}</Button>
          <Button onClick={() => runAction("快照表已复制", () => copyToClipboard(tableText(snapshots, snapshotColumns)), {
            key: "demo.copySnapshots",
            scope: "demo",
            refresh: false,
            pendingText: "正在复制快照表",
            description: "快照内容将按制表符格式写入剪贴板。",
            doneText: "快照表已复制，可直接粘贴到 Excel 或文档。"
          })} {...action("demo.copySnapshots", !hasSnapshots)}>{hasSnapshots ? "复制快照表" : "暂无快照可复制"}</Button>
          <Button icon={<DownloadOutlined />} onClick={() => runAction("验收用例 Excel 已导出", () => exportAcceptanceWorkbook(token), {
            key: "demo.exportWorkbook",
            scope: "demo",
            refresh: false,
            pendingText: "正在导出验收用例 Excel",
            description: "系统会按当前验收表版式自动填写当前验收快照。",
            doneText: "验收用例 Excel 下载已触发，请在浏览器下载记录中查看。"
          })} {...action("demo.exportWorkbook", !hasSnapshots)}>{hasSnapshots ? "导出验收用例 Excel" : "暂无验收表可导出"}</Button>
          </Space>
        </Space>
      </Card>
      <Card
        title={<Space><CloudSyncOutlined /> 扩展调度请求演示</Space>}
        extra={<Tag color={state.batch?.active_id ? "green" : "default"}>{state.batch?.active_id || "未生成批次"}</Tag>}
      >
        <Space direction="vertical" size={12} className="full-width">
          <Space wrap>
            <Button onClick={() => runAction("单次扩展调度演示已生成", () => api("POST", "/api/demo/extension-single", {}), {
              key: "demo.extensionSingle",
              scope: "demo",
              pendingText: "正在生成单次扩展调度演示",
              description: "系统会预置多辆快充/慢充车辆，并按单次总充电时长最短策略同时叫号。",
              doneText: "单次扩展调度结果已写入运营总览和快照表。"
            })} {...action("demo.extensionSingle")}>生成单次扩展演示</Button>
            <Button type="primary" onClick={() => runAction("批量扩展调度演示已生成", () => api("POST", "/api/demo/extension-batch", {}), {
              key: "demo.extensionBatch",
              scope: "demo",
              pendingText: "正在生成批量扩展调度演示",
              description: "系统会收满一批车辆，生成可分配任意类型充电桩的最短总完成时长计划。",
              doneText: "批量扩展调度计划已生成，可在下方表格和运营总览中查看。"
            })} {...action("demo.extensionBatch")}>生成批量扩展演示</Button>
          </Space>
          <Row gutter={[12, 12]}>
            <Col xs={24} md={8}><Statistic title="批量等待车辆" value={state.batch?.waiting_count || 0} /></Col>
            <Col xs={24} md={8}><Statistic title="批量触发数量" value={state.batch?.required_vehicle_count || 0} /></Col>
            <Col xs={24} md={8}><Statistic title="计划待装入车辆" value={state.batch?.backlog_count || 0} /></Col>
          </Row>
          <Table
            rowKey={(row) => `${row.pile_id}-${row.car_id}-${row.order}`}
            columns={batchPlanColumns}
            dataSource={batchPlanRows(state.batch)}
            pagination={{ pageSize: 8 }}
            scroll={{ x: 900 }}
          />
        </Space>
      </Card>
      <Row gutter={[16, 16]}>
        <Col xs={24} lg={10}>
          <Card title="默认事件时间线">
            <Timeline
              items={events.map((event) => ({
                color: event.executed || executedIndices.has(event.index) ? "green" : event.index === state.demo.index ? "blue" : "gray",
                children: (
                  <Space direction="vertical" size={6}>
                    <Space wrap>
                      <Text strong>{event.time}</Text>
                      <Tag color={event.executed || executedIndices.has(event.index) ? "green" : "default"}>
                        {event.executed || executedIndices.has(event.index) ? "已执行" : "未执行"}
                      </Tag>
                    </Space>
                    <Text code>{event.event}</Text>
                    <Button
                      size="small"
                      onClick={() => runAction(`已执行 ${event.time} 事件`, () => api("POST", "/api/demo/step", { index: event.index }), {
                        key: `demo.timeline.${event.index}`,
                        scope: "demo",
                        pendingText: `正在执行 ${event.time} 事件`,
                        description: "系统会按该时间点推进模拟时钟并提交对应验收事件。",
                        doneText: `${event.time} 的默认事件已执行，快照和时间线状态已刷新。`
                      })}
                      {...action(`demo.timeline.${event.index}`, event.executed || executedIndices.has(event.index))}
                    >
                      {event.executed || executedIndices.has(event.index) ? "已执行" : "执行此事件"}
                    </Button>
                  </Space>
                )
              }))}
            />
          </Card>
        </Col>
        <Col xs={24} lg={14}>
          <Card title="自定义/批量事件">
            <Form layout="inline" initialValues={{ start_time: "06:00", end_time: "09:30" }} onFinish={(values) => runAction("时间范围事件已执行", () => api("POST", "/api/demo/run-range", values), {
              key: "demo.runRange",
              scope: "demo",
              pendingText: "正在执行时间范围内的默认事件",
              description: "系统会筛选默认时间线中位于起止时间内且尚未执行的事件，并按时间顺序提交。",
              doneText: "时间范围内的默认事件已执行，快照和验收表数据已刷新。"
            })}>
              <Form.Item name="start_time" label="开始时间" rules={[{ required: true, message: "请输入开始时间" }]}>
                <Input placeholder="06:00" />
              </Form.Item>
              <Form.Item name="end_time" label="结束时间" rules={[{ required: true, message: "请输入结束时间" }]}>
                <Input placeholder="09:30" />
              </Form.Item>
              <Button htmlType="submit" type="primary" {...action("demo.runRange", demoDone)}>
                {demoDone ? "默认事件已全部执行" : "执行时间范围"}
              </Button>
            </Form>
            <Divider />
            <Form layout="vertical" onFinish={(values) => runAction("自定义事件已执行", async () => {
              for (const raw of values.events.split(/\n+/)) {
                const line = raw.trim();
                if (!line) continue;
                const match = line.match(/^(\d{1,2}:\d{2}(?::\d{2})?)\s+(\(.+\))$/);
                await api("POST", "/api/demo/event", match ? { time: match[1], event: match[2] } : { event: line });
              }
            }, {
              key: "demo.customEvents",
              scope: "demo",
              pendingText: "正在执行自定义事件",
              description: "系统会按行解析事件文本，并在执行后刷新验收快照。",
              doneText: "自定义事件已执行，进度和快照表已同步。"
            })}>
              <Form.Item name="events" label="事件文本">
                <Input.TextArea rows={8} placeholder={"06:00 (A,V1,T,40)\n(A,V2,T,30)"} />
              </Form.Item>
              <Button htmlType="submit" type="primary" {...action("demo.customEvents")}>按行执行</Button>
            </Form>
          </Card>
        </Col>
      </Row>
      <Card title="验收快照表">
        <Table columns={snapshotColumns} dataSource={snapshots.map((row, index) => ({ ...row, key: index }))} scroll={{ x: 1500 }} pagination={{ pageSize: 10 }} />
      </Card>
    </Space>
  );
}

async function exportAcceptanceWorkbook(token) {
  const res = await fetch("/api/demo/snapshots.xlsx", { headers: { Authorization: `Bearer ${token}` } });
  if (!res.ok) throw new Error("验收用例 Excel 导出失败");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "作业验收用例-自动填写.xlsx";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

async function uploadAcceptanceTemplate(file, api) {
  if (!file.name.toLowerCase().endsWith(".xlsx")) {
    throw new Error("请上传 .xlsx 格式的验收表");
  }
  const contentBase64 = await readFileAsBase64(file);
  return api("POST", "/api/demo/template", {
    filename: file.name,
    content_base64: contentBase64
  });
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || "");
      resolve(result.includes(",") ? result.split(",", 2)[1] : result);
    };
    reader.onerror = () => reject(new Error("验收表读取失败"));
    reader.readAsDataURL(file);
  });
}

function tableText(rows, columns) {
  const headers = columns.map((col) => col.title).join("\t");
  const body = rows.map((row) => columns.map((col) => row[col.dataIndex] ?? "").join("\t")).join("\n");
  return `${headers}\n${body}`;
}

function batchPlanRows(batch) {
  const plan = batch?.plan || {};
  const rows = [];
  Object.entries(plan).forEach(([pileId, items]) => {
    (items || []).forEach((item, index) => {
      rows.push({
        key: `${pileId}-${item.request_id || item.car_id}-${index}`,
        pile_id: pileId,
        order: index + 1,
        car_id: item.car_id,
        mode: item.mode,
        requested_kwh: item.requested_kwh,
        duration_minutes: item.duration_minutes
      });
    });
  });
  return rows;
}

const serverFunctionColumns = [
  { title: "服务器职责", dataIndex: "name", fixed: "left" },
  { title: "状态", dataIndex: "status", render: (value) => <Tag color="green">{value}</Tag> },
  { title: "当前数据", dataIndex: "evidence" }
];

const serverUserColumns = [
  { title: "用户编号", dataIndex: "id", fixed: "left" },
  { title: "用户名", dataIndex: "username" },
  { title: "角色", dataIndex: "role", render: (role) => <Tag color={roleColor(role)}>{roleLabel(role)}</Tag> },
  { title: "车辆编号", dataIndex: "car_id", render: (value) => value || "-" },
  { title: "电池容量", dataIndex: "battery_capacity", render: (value) => value ? `${fixed(value)} 度` : "-" }
];

const serverRequestColumns = [
  { title: "请求编号", dataIndex: "id", fixed: "left" },
  { title: "车辆", dataIndex: "car_id" },
  { title: "排队号码", dataIndex: "queue_number" },
  { title: "充电模式", dataIndex: "mode_label" },
  { title: "请求电量", dataIndex: "requested_kwh", render: fixed },
  { title: "当前状态", dataIndex: "status", render: (value) => <Tag color={statusColor(value)}>{value}</Tag> },
  { title: "当前位置", dataIndex: "location" },
  { title: "充电桩", dataIndex: "pile_id", render: (value) => value || "-" },
  { title: "前车数量", dataIndex: "ahead_count" }
];

const serverPileColumns = [
  { title: "充电桩", dataIndex: "id", fixed: "left" },
  { title: "类型", dataIndex: "mode_label" },
  { title: "状态", dataIndex: "status", render: (value) => <Tag color={statusColor(value)}>{value}</Tag> },
  { title: "当前车辆", dataIndex: "current_car", render: (value) => value || "-" },
  { title: "队列车辆", dataIndex: "queue_len" },
  { title: "计划队列", render: (_, row) => row.planned_queue?.length || 0 },
  { title: "累计次数", render: (_, row) => row.stats?.sessions || 0 },
  { title: "累计时长", render: (_, row) => `${fixed(row.stats?.duration_minutes)} 分钟` },
  { title: "累计电量", render: (_, row) => fixed(row.stats?.kwh) },
  { title: "累计费用", render: (_, row) => fixed(row.stats?.total_fee) }
];

const billColumns = [
  { title: "详单编号", dataIndex: "id", fixed: "left" },
  { title: "生成时间", dataIndex: "generated_time" },
  { title: "车辆", dataIndex: "car_id" },
  { title: "充电桩", dataIndex: "pile_id" },
  { title: "充电电量", dataIndex: "charged_kwh", render: fixed },
  { title: "充电时长", dataIndex: "duration_minutes", render: (v) => `${fixed(v)} 分钟` },
  { title: "启动时间", dataIndex: "start_time" },
  { title: "停止时间", dataIndex: "stop_time" },
  { title: "充电费", dataIndex: "charge_fee", render: fixed },
  { title: "服务费", dataIndex: "service_fee", render: fixed },
  { title: "总费用", dataIndex: "total_fee", render: fixed },
  { title: "结束原因", dataIndex: "reason" }
];

const reportColumns = [
  { title: "时间", dataIndex: "period" },
  { title: "充电桩编号", dataIndex: "pile_id" },
  { title: "累计充电次数", dataIndex: "sessions" },
  { title: "累计充电时长", dataIndex: "duration_minutes", render: (v) => `${fixed(v)} 分钟` },
  { title: "累计充电量", dataIndex: "kwh", render: fixed },
  { title: "累计充电费用", dataIndex: "charge_fee", render: fixed },
  { title: "累计服务费用", dataIndex: "service_fee", render: fixed },
  { title: "累计总费用", dataIndex: "total_fee", render: fixed }
];

const batchPlanColumns = [
  { title: "目标充电桩", dataIndex: "pile_id", fixed: "left" },
  { title: "计划顺序", dataIndex: "order" },
  { title: "车辆", dataIndex: "car_id" },
  { title: "分配模式", dataIndex: "mode" },
  { title: "请求电量", dataIndex: "requested_kwh", render: fixed },
  { title: "预计占用时长", dataIndex: "duration_minutes", render: (v) => `${fixed(v)} 分钟` }
];

const snapshotColumns = [
  { title: "时刻", dataIndex: "时刻", fixed: "left" },
  { title: "事件", dataIndex: "事件" },
  { title: "快充1", dataIndex: "快充1" },
  { title: "快充2", dataIndex: "快充2" },
  { title: "慢充1", dataIndex: "慢充1" },
  { title: "慢充2", dataIndex: "慢充2" },
  { title: "慢充3", dataIndex: "慢充3" },
  { title: "等候区", dataIndex: "等候区", width: 260 },
  { title: "结果", dataIndex: "结果" },
  { title: "完整队列", dataIndex: "完整队列", width: 360 }
];
