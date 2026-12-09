/* global Vue */
(function () {
  const { defineComponent } = Vue;

  // 三面同源一致卡：空帧计数面 / 有效吊次册面 / 廊面，缺一处即假绿
  const ConsistencyCard = defineComponent({
    name: "ConsistencyCard",
    props: ["api", "berthId"],
    emits: ["toast"],
    data() {
      return { status: null, loading: false };
    },
    mounted() {
      this.load();
    },
    watch: {
      berthId() {
        this.load();
      },
    },
    methods: {
      async load() {
        if (!this.berthId) return;
        this.loading = true;
        try {
          this.status = await this.api.emptyFrameStatus(this.berthId);
        } catch (e) {
          this.$emit("toast", e.message);
        } finally {
          this.loading = false;
        }
      },
    },
    template: `
    <div class="result-card consistency" v-if="status">
      <h3>
        空帧三面同源
        <span :class="['pill', status.consistent ? 'ok' : 'bad']">
          {{ status.consistent ? '一致' : '假绿风险' }}
        </span>
        <span class="pill warn" v-if="!status.policy">未选定路径</span>
        <span class="pill ok" v-else>{{ status.policy === 'A' ? '甲路径·零增' : '乙路径·廊草稿' }}</span>
      </h3>
      <div class="stats">
        <div class="stat">空帧计数面<br /><b>{{ status.surfaces.empty_count.total }}</b> 事件
          <div class="small muted">丢弃 {{ status.surfaces.empty_count.dropped }} ·
            草稿 {{ status.surfaces.empty_count.draft }} ·
            无效 {{ status.surfaces.empty_count.invalid }}</div>
        </div>
        <div class="stat">有效吊次册面<br /><b>{{ status.surfaces.ledger.formal_total }}</b> 吊
          <div class="small muted">主链路应记 {{ status.surfaces.ledger.stream_expected_valid }}
            · 实记 {{ status.surfaces.ledger.stream_formal_actual }}</div>
        </div>
        <div class="stat">廊面空帧记录<br /><b>{{ status.surfaces.gallery.empty_total }}</b> 条
          <div class="small muted">草稿 {{ status.surfaces.gallery.draft }} ·
            已裁定无效 {{ status.surfaces.gallery.invalid }}</div>
        </div>
      </div>
      <p class="small muted">
        校验：册面 {{ status.checks.ledger_ok ? '✓' : '✗' }} ·
        计数面 {{ status.checks.events_ok ? '✓' : '✗' }} ·
        廊面 {{ status.checks.gallery_ok ? '✓' : '✗' }}
        <button class="ghost small-btn" @click="load">刷新</button>
      </p>
    </div>`,
  });

  const LoginView = defineComponent({
    name: "LoginView",
    props: ["api"],
    emits: ["login", "toast"],
    data() {
      return {
        username: "quay01",
        password: "quay01",
        loading: false,
        health: null,
      };
    },
    mounted() {
      this.api.health().then((h) => (this.health = h)).catch(() => {});
    },
    methods: {
      async submit() {
        this.loading = true;
        try {
          const user = await this.api.login(this.username, this.password);
          this.$emit("login", user);
        } catch (e) {
          this.$emit("toast", e.message || "登录失败");
        } finally {
          this.loading = false;
        }
      },
    },
    template: `
    <section class="panel login-panel">
      <h1>码头值班登录</h1>
      <p class="muted">账号 quay01 / quay01 · COBS/SLIP 填充帧遥测</p>
      <form class="form-grid" @submit.prevent="submit">
        <label>值班账号<input v-model="username" autocomplete="username" /></label>
        <label>口令<input v-model="password" type="password" autocomplete="current-password" /></label>
        <button class="primary" :disabled="loading">{{ loading ? '校验中…' : '进入控制台' }}</button>
      </form>
      <p class="footnote" v-if="health">服务状态 {{ health.status }} · 库 {{ health.db }}</p>
    </section>`,
  });

  const FeedView = defineComponent({
    name: "FeedView",
    props: ["api"],
    emits: ["toast"],
    components: { ConsistencyCard },
    data() {
      return {
        berths: [],
        feeds: [],
        form: { berth_id: 1, hoist_label: "HOIST-01", payload: "QCARGO-吊具姿态|北岸|序列001" },
        lastResult: null,
        ef: { berth_id: 4, policy: null, streamHex: "", result: null, sample: null },
      };
    },
    async mounted() {
      await this.refresh();
      await this.efLoadPolicy();
    },
    methods: {
      async refresh() {
        try {
          const b = await this.api.berths();
          this.berths = b.items || [];
          if (this.berths.length && !this.form.berth_id) {
            this.form.berth_id = this.berths[0].id;
          }
          const f = await this.api.feeds();
          this.feeds = f.items || [];
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
      async submitFeed() {
        try {
          const res = await this.api.feed({
            berth_id: Number(this.form.berth_id),
            hoist_label: this.form.hoist_label,
            payload: this.form.payload,
          });
          this.lastResult = res;
          this.$emit("toast", res.ok ? "投喂成功，已生成 SLIP 帧" : "投喂失败");
          await this.refresh();
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
      async efLoadPolicy() {
        try {
          const p = await this.api.emptyFramePolicy(Number(this.ef.berth_id));
          this.ef.policy = p.path || null;
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
      async efSetPolicy(path) {
        try {
          const r = await this.api.emptyFrameSetPolicy({
            berth_id: Number(this.ef.berth_id),
            path,
          });
          if (r.ok) {
            this.ef.policy = r.path;
            this.$emit("toast", "已选定" + (path === "A" ? "甲" : "乙") + "路径，当班不许改口");
          } else {
            this.$emit("toast", r.detail || r.error);
          }
          await this.efLoadPolicy();
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
      async efLoadSample() {
        try {
          const s = await this.api.emptyFrameSample();
          this.ef.sample = s.sample;
          this.ef.streamHex = s.sample.stream_hex;
          this.ef.berth_id = s.sample.berth_id;
          await this.efLoadPolicy();
          this.$emit("toast", "已载入样本 " + s.sample.id);
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
      async efIngest() {
        try {
          const r = await this.api.emptyFrameIngest({
            berth_id: Number(this.ef.berth_id),
            hoist_label: (this.ef.sample && this.ef.sample.hoist_label) || "HOIST-STREAM",
            stream_hex: this.ef.streamHex,
          });
          this.ef.result = r;
          this.$emit(
            "toast",
            r.ok
              ? (r.duplicate ? "重复流已去重" : "主链路落账完成") +
                " · 有效+" + r.valid_frames + " 空帧" + r.empty_frames
              : r.detail || r.error
          );
          await this.efLoadPolicy();
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
    },
    computed: {
      helpHtml() {
        return window.CobsquayHelp ? window.CobsquayHelp.renderHelp("feed") : "";
      },
    },
    template: `
    <section class="split">
      <div class="panel">
        <h2>吊次遥测投喂</h2>
        <p class="muted">明文载荷经 COBS 再 SLIP 封帧，供沙箱试解与正式升册。</p>
        <form class="form-grid" @submit.prevent="submitFeed">
          <label>泊位
            <select v-model="form.berth_id">
              <option v-for="b in berths" :key="b.id" :value="b.id">{{ b.code }} · {{ b.name }}</option>
            </select>
          </label>
          <label>吊具标号<input v-model="form.hoist_label" /></label>
          <label>载荷文本<textarea v-model="form.payload" rows="4"></textarea></label>
          <button class="primary">生成填充帧并入库</button>
        </form>
        <div v-if="lastResult && lastResult.ok" class="result-card">
          <h3>最近帧摘要</h3>
          <p>feed #{{ lastResult.feed_id }} · 长 {{ lastResult.stuffed_len }} 字节</p>
          <pre class="hex">{{ lastResult.stuffed_hex }}</pre>
        </div>
        <div class="result-card">
          <h3>空帧流主链路 <span class="pill bad">刀3</span></h3>
          <p class="muted">双END空帧禁计有效吊次：两枚END贴在一起是空吊，不是有效吊次。</p>
          <div class="inline-form">
            <select v-model="ef.berth_id" @change="efLoadPolicy">
              <option v-for="b in berths" :key="b.id" :value="b.id">{{ b.code }} · {{ b.name }}</option>
            </select>
            <span v-if="ef.policy" class="pill ok">
              {{ ef.policy === 'A' ? '甲路径·空帧零增' : '乙路径·廊草稿裁定' }}
            </span>
            <template v-else>
              <button class="ghost" @click="efSetPolicy('A')">选定甲路径</button>
              <button class="ghost" @click="efSetPolicy('B')">选定乙路径</button>
            </template>
            <button class="ghost" @click="efLoadSample">载入样本 QY-END-EMPTY-03</button>
          </div>
          <p class="small muted" v-if="ef.policy">当班选定后不许改口；空帧记账只留一种，两边不得混用。</p>
          <label>流十六进制<textarea v-model="ef.streamHex" rows="3" class="mono"></textarea></label>
          <div class="inline-form">
            <button class="primary" @click="efIngest" :disabled="!ef.streamHex">投喂主链路</button>
          </div>
          <div v-if="ef.result && ef.result.ok" class="result-card ok">
            <p>
              有效吊次 +{{ ef.result.valid_frames }}（册 {{ ef.result.formal_before }} →
              {{ ef.result.formal_after }}）· 空帧 {{ ef.result.empty_frames }}
              （{{ ef.result.empty_accounting === 'gallery_draft' ? '进拒帧廊草稿' : '丢弃零增' }}）
              · 坏帧 {{ ef.result.bad_frames }}
              <span v-if="ef.result.duplicate" class="pill warn">重复流已去重</span>
            </p>
          </div>
          <div v-if="ef.result && !ef.result.ok" class="result-card bad">
            <p>{{ ef.result.detail || ef.result.error }}</p>
          </div>
          <consistency-card :api="api" :berth-id="Number(ef.berth_id)" ref="efCard"
            @toast="(m) => $emit('toast', m)" v-if="ef.result" :key="ef.result.ingest_id" />
        </div>
        <div v-html="helpHtml"></div>
      </div>
      <div class="panel table-panel">
        <h3>近期投喂</h3>
        <table>
          <thead><tr><th>ID</th><th>泊位</th><th>吊具</th><th>预览</th><th>时间</th></tr></thead>
          <tbody>
            <tr v-for="row in feeds" :key="row.id">
              <td>{{ row.id }}</td><td>{{ row.berth_code }}</td><td>{{ row.hoist_label }}</td>
              <td class="mono">{{ row.payload_preview }}</td><td>{{ row.created_at }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>`,
  });

  const SandboxView = defineComponent({
    name: "SandboxView",
    props: ["api"],
    emits: ["toast"],
    data() {
      return {
        feeds: [],
        frameHex: "",
        feedId: null,
        result: null,
        cuts: [],
      };
    },
    async mounted() {
      try {
        const f = await this.api.feeds();
        this.feeds = f.items || [];
        if (this.feeds[0]) {
          this.feedId = this.feeds[0].id;
          this.frameHex = this.feeds[0].stuffed_hex;
        }
        const c = await this.api.cuts();
        this.cuts = c.items || [];
      } catch (e) {
        this.$emit("toast", e.message);
      }
    },
    methods: {
      pickFeed(id) {
        const row = this.feeds.find((x) => x.id === id);
        if (row) this.frameHex = row.stuffed_hex;
      },
      async runDecode() {
        try {
          this.result = await this.api.sandbox({ frame_hex: this.frameHex, feed_id: this.feedId });
          this.$emit("toast", this.result.decode_ok ? "沙箱试解通过" : "试解失败，见详情");
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
      async probeCut(id) {
        try {
          const r = await this.api.cutProbe(id, { frame_hex: this.frameHex });
          this.$emit("toast", "刀" + id + " → " + r.status);
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
    },
    template: `
    <section class="panel">
      <h2>填充帧沙箱</h2>
      <p class="muted">在此试解 SLIP+COBS，不写正式吊次册；十五刀探测返回 pending。</p>
      <div class="sandbox-grid">
        <label>关联投喂
          <select v-model="feedId" @change="pickFeed(Number(feedId))">
            <option v-for="f in feeds" :key="f.id" :value="f.id">#{{ f.id }} {{ f.hoist_label }}</option>
          </select>
        </label>
        <label>帧十六进制<textarea v-model="frameHex" rows="6" class="mono"></textarea></label>
        <button class="primary" @click="runDecode">试解帧</button>
      </div>
      <div v-if="result" class="result-card" :class="{ ok: result.decode_ok, bad: !result.decode_ok }">
        <h3>试解结果</h3>
        <p>通过：{{ result.decode_ok ? '是' : '否' }}</p>
        <p v-if="result.slip_error">SLIP：{{ result.slip_error }}</p>
        <p v-if="result.cobs_error">COBS：{{ result.cobs_error }}</p>
        <p v-if="result.roundtrip">往返载荷 {{ result.roundtrip.payload_hex }}</p>
      </div>
      <div class="cuts-grid">
        <button v-for="c in cuts" :key="c.cut_id" class="ghost" @click="probeCut(c.cut_id)">
          刀{{ c.cut_id }} {{ c.title }}
        </button>
      </div>
    </section>`,
  });

  const FormalView = defineComponent({
    name: "FormalView",
    props: ["api"],
    emits: ["toast"],
    components: { ConsistencyCard },
    data() {
      return { items: [], feedId: "", versionId: 1, statusBerth: 4, berths: [] };
    },
    async mounted() {
      await this.load();
      try {
        const b = await this.api.berths();
        this.berths = b.items || [];
      } catch (e) {
        /* ignore */
      }
    },
    methods: {
      async load() {
        try {
          const res = await this.api.formalList();
          this.items = res.items || [];
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
      async commit() {
        try {
          const res = await this.api.formalCommit({
            feed_id: Number(this.feedId),
            frame_version_id: Number(this.versionId),
          });
          this.$emit("toast", res.ok ? "已写入正式册 序" + res.sequence_no : res.error || "失败");
          await this.load();
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
    },
    template: `
    <section class="panel">
      <h2>正式吊次册</h2>
      <p class="muted">仅 decode 通过且版本已登记之投喂可升册；双END空帧禁计有效吊次。</p>
      <div class="inline-form">
        <label>投喂 ID<input v-model="feedId" /></label>
        <label>帧版本<input v-model="versionId" type="number" min="1" /></label>
        <button class="primary" @click="commit">确认升册</button>
        <button class="ghost" @click="load">刷新</button>
        <select v-model="statusBerth">
          <option v-for="b in berths" :key="b.id" :value="b.id">{{ b.code }} · {{ b.name }}</option>
        </select>
      </div>
      <consistency-card :api="api" :berth-id="Number(statusBerth)"
        @toast="(m) => $emit('toast', m)" />
      <table>
        <thead><tr><th>序</th><th>泊位</th><th>吊具</th><th>版本</th><th>载荷</th><th>时间</th></tr></thead>
        <tbody>
          <tr v-for="row in items" :key="row.id">
            <td>{{ row.sequence_no }}</td>
            <td>{{ row.berth_code }}</td>
            <td>{{ row.hoist_label }}</td>
            <td>{{ row.version_label }}</td>
            <td class="mono">{{ row.payload_hex }}</td>
            <td>{{ row.committed_at }}</td>
          </tr>
        </tbody>
      </table>
    </section>`,
  });

  const RefuseView = defineComponent({
    name: "RefuseView",
    props: ["api"],
    emits: ["toast"],
    components: { ConsistencyCard },
    data() {
      return {
        items: [],
        summary: {},
        probeHex: "c0c0",
        statusBerth: 4,
        emptyEvents: [],
      };
    },
    async mounted() {
      await this.reload();
    },
    methods: {
      async reload() {
        try {
          const res = await this.api.refuseList();
          this.items = res.items || [];
          this.summary = res.summary || {};
          const ev = await this.api.emptyFrameEvents(Number(this.statusBerth));
          this.emptyEvents = ev.items || [];
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
      async probe() {
        try {
          await this.api.refuseProbe({ frame_hex: this.probeHex, source: "ui" });
          this.$emit("toast", "已探测帧");
          await this.reload();
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
      async adjudicate(eventId) {
        try {
          const r = await this.api.emptyFrameAdjudicate(eventId);
          this.$emit("toast", r.ok ? "已裁定无效，不得晋升" : r.detail || r.error);
          await this.reload();
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
    },
    template: `
    <section class="panel">
      <h2>拒帧廊</h2>
      <p class="muted">展示被拒帧与原因，禁止与正式册混读假绿；乙路径空帧草稿在此裁定。</p>
      <p>累计 {{ summary.total || 0 }} 条</p>
      <div class="inline-form">
        <input v-model="probeHex" class="mono wide" />
        <button @click="probe">探测并登记</button>
      </div>
      <consistency-card :api="api" :berth-id="Number(statusBerth)"
        @toast="(m) => $emit('toast', m)" />
      <div class="result-card" v-if="emptyEvents.length">
        <h3>空帧事件（泊位 {{ statusBerth }}）</h3>
        <table>
          <thead><tr><th>事件</th><th>路径</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="ev in emptyEvents" :key="ev.id">
              <td>#{{ ev.id }} · 帧位 {{ ev.frame_index }}</td>
              <td>{{ ev.path === 'A' ? '甲' : '乙' }}</td>
              <td>
                <span :class="['pill', ev.status === 'draft' ? 'warn' : (ev.status === 'invalid' ? 'bad' : 'ok')]">
                  {{ ev.status === 'draft' ? '草稿待裁定' : (ev.status === 'invalid' ? '已裁定无效' : '已丢弃零增') }}
                </span>
              </td>
              <td>
                <button v-if="ev.status === 'draft'" class="ghost small-btn"
                  @click="adjudicate(ev.id)">裁定无效</button>
                <span v-else class="muted small">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <table>
        <thead><tr><th>来源</th><th>原因</th><th>裁定</th><th>说明</th><th>帧</th></tr></thead>
        <tbody>
          <tr v-for="row in items" :key="row.id">
            <td>{{ row.source }}</td>
            <td><span class="pill bad">{{ row.display_status }}</span></td>
            <td>
              <span :class="['pill', row.adjudication === 'draft' ? 'warn' : (row.adjudication === 'invalid' ? 'bad' : 'ok')]">
                {{ row.adjudication_label }}
              </span>
            </td>
            <td>{{ row.reason_text }}</td>
            <td class="mono small">{{ row.frame_hex }}</td>
          </tr>
        </tbody>
      </table>
    </section>`,
  });

  const LinePerfView = defineComponent({
    name: "LinePerfView",
    props: ["api"],
    emits: ["toast"],
    data() {
      return {
        board: { samples: [], aggregate: {} },
        form: { berth_id: 1, bps: 110000, budget_bps: 128000 },
        berths: [],
      };
    },
    async mounted() {
      try {
        const b = await this.api.berths();
        this.berths = b.items || [];
      } catch (e) {
        /* ignore */
      }
      await this.refresh();
    },
    methods: {
      async refresh() {
        try {
          this.board = await this.api.lineBoard();
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
      async sample() {
        try {
          await this.api.lineSample({
            berth_id: Number(this.form.berth_id),
            bps: Number(this.form.bps),
            budget_bps: Number(this.form.budget_bps),
          });
          this.$emit("toast", "已记录线速采样");
          await this.refresh();
        } catch (e) {
          this.$emit("toast", e.message);
        }
      },
    },
    template: `
    <section class="panel">
      <h2>线速稳定板</h2>
      <p class="muted">对比预算线速与实测，越阈不得标齐套绿。</p>
      <div class="stats">
        <div class="stat">均值 {{ Number(board.aggregate.avg_bps || 0).toFixed(0) }} bps</div>
        <div class="stat">峰值 {{ Number(board.aggregate.peak_bps || 0).toFixed(0) }} bps</div>
        <div class="stat">越阈次数 {{ board.aggregate.over_count || 0 }}</div>
      </div>
      <div class="inline-form">
        <select v-model="form.berth_id">
          <option v-for="b in berths" :key="b.id" :value="b.id">{{ b.code }}</option>
        </select>
        <input v-model="form.bps" type="number" placeholder="实测 bps" />
        <input v-model="form.budget_bps" type="number" placeholder="预算 bps" />
        <button class="primary" @click="sample">录入采样</button>
      </div>
      <table>
        <thead><tr><th>泊位</th><th>实测</th><th>预算</th><th>稳定</th><th>齐套</th><th>时间</th></tr></thead>
        <tbody>
          <tr v-for="s in board.samples" :key="s.id">
            <td>{{ s.berth_code }}</td>
            <td>{{ s.bps }}</td>
            <td>{{ s.budget_bps }}</td>
            <td>{{ s.stable_label }}</td>
            <td><span :class="['pill', s.kit_green && s.stable ? 'ok' : 'warn']">{{ s.kit_label }}</span></td>
            <td>{{ s.sampled_at }}</td>
          </tr>
        </tbody>
      </table>
    </section>`,
  });

  window.CobsquayViews = {
    LoginView,
    FeedView,
    SandboxView,
    FormalView,
    RefuseView,
    LinePerfView,
    ConsistencyCard,
  };
})();