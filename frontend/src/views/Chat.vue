<template>
  <div class="chat-page">
    <el-card class="conv-card" :body-style="{ padding: '0' }">
      <template #header>
        <div class="conv-header">
          <span class="conv-heading">会话</span>
          <el-button type="primary" link :disabled="streaming" @click="newConversation">
            新建会话
          </el-button>
        </div>
      </template>
      <div class="conv-list">
        <div
          v-for="item in conversations"
          :key="item.id"
          class="conv-item"
          :class="{ active: item.id === conversationId }"
          @click="openConversation(item)"
        >
          <div class="conv-info">
            <div class="conv-title" :title="item.title">{{ item.title }}</div>
            <div class="conv-meta">
              {{ formatTime(item.last_active_time) }} · {{ item.message_count }} 条消息
            </div>
          </div>
          <el-button
            class="conv-delete"
            link
            type="danger"
            :disabled="streaming"
            @click.stop="removeConversation(item)"
          >
            删除
          </el-button>
        </div>
        <div v-if="!conversations.length" class="conv-empty">
          还没有会话，发一条消息就会自动创建
        </div>
      </div>
    </el-card>

    <el-card class="chat-card" :body-style="{ padding: '0' }">
      <template #header>
        <div class="chat-header">
          <div class="chat-title">{{ currentTitle }}</div>
        </div>
      </template>

      <div ref="scrollRef" class="chat-body">
        <div v-for="(message, index) in messages" :key="index" class="chat-row" :class="message.role">
          <div class="bubble" :class="message.role">
            <!-- 助手回答按 Markdown 渲染；内容已用 DOMPurify 净化 -->
            <div
              v-if="message.role === 'assistant' && message.content"
              class="markdown"
              v-html="renderMarkdown(message.content)"
            ></div>
            <div v-else-if="message.content" class="plain">{{ message.content }}</div>
            <div v-else-if="message.pending" class="pending">正在思考…</div>
          </div>

          <!-- 处理过程单独展示，不混进回答气泡，也不写进历史 -->
          <div
            v-if="message.role === 'assistant' && message.steps && message.steps.length"
            class="steps"
          >
            <div v-for="(step, stepIndex) in message.steps" :key="stepIndex" class="step">
              <span class="step-name">{{ step.label }}</span>
              <span class="step-state" :class="step.done ? (step.ok ? 'ok' : 'fail') : 'doing'">
                {{ step.done ? (step.ok ? '已完成' : '失败') : '进行中' }}
              </span>
            </div>
          </div>

          <!-- 待确认的学习计划：模型只有提案权，用户点击确认后后端才落库 -->
          <div
            v-if="message.role === 'assistant' && message.planProposal"
            class="proposal-card"
          >
            <div class="proposal-head">
              <span class="proposal-title">学习计划提案</span>
              <span class="proposal-status" :class="message.planProposal.status">
                {{ proposalStatusText(message.planProposal.status) }}
              </span>
            </div>
            <div class="proposal-preview">{{ proposalPreview(message.planProposal.content) }}</div>
            <div
              v-if="message.planProposal.tasks && message.planProposal.tasks.length"
              class="proposal-tasks"
            >
              含 {{ message.planProposal.tasks.length }} 项结构化任务，确认保存后可在「学习计划」页勾选完成
            </div>
            <div v-if="message.planProposal.status === 'pending'" class="proposal-actions">
              <el-button
                type="primary"
                size="small"
                :loading="confirmingId === message.planProposal.id"
                :disabled="streaming"
                @click="confirmProposal(message)"
              >
                确认保存
              </el-button>
              <el-button size="small" :disabled="streaming" @click="cancelProposal(message)">
                取消
              </el-button>
            </div>
          </div>

          <div v-if="message.error" class="bubble-error">{{ message.error }}</div>
        </div>
      </div>

      <div class="chat-footer">
        <div v-if="statusText" class="status">{{ statusText }}</div>
        <el-input
          v-model="question"
          type="textarea"
          :rows="2"
          resize="none"
          maxlength="1000"
          placeholder="问点什么，例如：我明天有什么课？"
          @keydown.enter.exact.prevent="handleSend"
        />
        <div class="actions">
          <el-button v-if="streaming" @click="handleStop">停止回答</el-button>
          <el-button type="primary" :loading="streaming" @click="handleSend">发送</el-button>
        </div>
      </div>
    </el-card>
  </div>
</template>

<script setup>
defineOptions({ name: 'Chat' })

import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import DOMPurify from 'dompurify'
import { marked } from 'marked'
import {
  deleteConversation as deleteConversationApi,
  listConversationMessages,
  listConversations,
  streamChat
} from '@/api/chat'
import { cancelStudyPlanProposal, confirmStudyPlanProposal } from '@/api/studyPlan'

const WELCOME = '你好，我是校园课程助手。你可以查询自己的课表、提问课程资料，也可以让我制定学习计划；需要保存时我会先生成待确认计划，你点击「确认保存」后才会写入学习计划。'

// 工具名 -> 页面上的中文说明，后端只回工具名
const toolLabels = {
  get_my_schedules: '查询我的课表',
  search_course_docs: '检索课程资料',
  save_study_plan: '生成待确认学习计划'
}

const conversations = ref([])
// 当前会话 ID；null 表示新会话，发送第一条消息后由后端创建并在 done 事件里返回
const conversationId = ref(null)
const messages = ref([{ role: 'assistant', content: WELCOME, steps: [] }])
const question = ref('')
const streaming = ref(false)
const statusText = ref('')
const scrollRef = ref(null)
const confirmingId = ref(null)

const currentTitle = computed(() => {
  const active = conversations.value.find((item) => item.id === conversationId.value)
  return active ? active.title : '新会话'
})

let controller = null

function renderMarkdown(text) {
  // marked 会把 Markdown 转成 HTML，DOMPurify 负责去掉危险标签与属性
  return DOMPurify.sanitize(marked.parse(text || ''))
}

function scrollToBottom() {
  nextTick(() => {
    const el = scrollRef.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

function labelOf(name) {
  return toolLabels[name] || name
}

function proposalStatusText(status) {
  if (status === 'confirmed') return '已保存'
  if (status === 'cancelled') return '已取消'
  return '待确认'
}

function proposalPreview(text, maxLen = 90) {
  if (!text) return ''
  const plain = String(text)
    .replace(/\r\n/g, '\n')
    .replace(/[#*_>`|]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return plain.length > maxLen ? `${plain.slice(0, maxLen)}…` : plain
}

async function confirmProposal(message) {
  const proposal = message.planProposal
  if (!proposal || proposal.status !== 'pending' || confirmingId.value !== null) return
  confirmingId.value = proposal.id
  try {
    const res = await confirmStudyPlanProposal(proposal.id)
    if (res.code === 200) {
      proposal.status = 'confirmed'
      proposal.plan_id = res.data?.id ?? proposal.plan_id
      ElMessage.success('已保存到学习计划')
    }
  } catch {
    // 请求拦截器已经提示错误
  } finally {
    confirmingId.value = null
  }
}

async function cancelProposal(message) {
  const proposal = message.planProposal
  if (!proposal || proposal.status !== 'pending') return
  try {
    const res = await cancelStudyPlanProposal(proposal.id)
    if (res.code === 200) {
      proposal.status = 'cancelled'
      ElMessage.info('已取消保存')
    }
  } catch {
    // 请求拦截器已经提示错误
  }
}

function formatTime(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n) => String(n).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

async function loadConversations() {
  try {
    const res = await listConversations({ page: 1, page_size: 50 })
    conversations.value = res.data?.list || []
  } catch {
    // 请求拦截器已经提示错误，这里保留当前列表
  }
}

function newConversation() {
  if (streaming.value) return
  conversationId.value = null
  messages.value = [{ role: 'assistant', content: WELCOME, steps: [] }]
  statusText.value = ''
  scrollToBottom()
}

async function openConversation(conv) {
  if (streaming.value || conv.id === conversationId.value) return
  try {
    const res = await listConversationMessages(conv.id)
    const list = res.data || []
    conversationId.value = conv.id
    messages.value = list.length
      ? list.map((item) => ({
          role: item.role,
          content: item.content,
          steps: [],
          planProposal: item.plan_proposal || null
        }))
      : [{ role: 'assistant', content: WELCOME, steps: [] }]
    statusText.value = ''
    scrollToBottom()
  } catch {
    // 请求拦截器已经提示错误
  }
}

async function removeConversation(conv) {
  if (streaming.value) return
  try {
    await ElMessageBox.confirm(`删除会话「${conv.title}」及其全部消息？`, '删除会话', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消'
    })
  } catch {
    return
  }
  try {
    await deleteConversationApi(conv.id)
    if (conversationId.value === conv.id) newConversation()
    await loadConversations()
  } catch {
    // 请求拦截器已经提示错误
  }
}

function handleSend() {
  const text = question.value.trim()
  if (!text) {
    ElMessage.warning('请先输入问题')
    return
  }
  if (streaming.value) return

  messages.value.push({ role: 'user', content: text, steps: [] })
  // 用一个占位消息承接流式内容，避免每来一个 token 就改动数组结构
  const answer = { role: 'assistant', content: '', steps: [], pending: true, error: '' }
  messages.value.push(answer)
  const current = messages.value[messages.value.length - 1]

  question.value = ''
  statusText.value = ''
  streaming.value = true
  controller = new AbortController()
  scrollToBottom()

  // 历史消息由后端按 conversation_id 读取，这里不再上传本地历史
  const payload = { question: text }
  if (conversationId.value !== null) payload.conversation_id = conversationId.value

  streamChat(payload, (event) => {
    switch (event.type) {
      case 'status':
        statusText.value = event.message || ''
        break
      case 'tool_start':
        current.pending = false
        current.steps.push({ name: event.name, label: labelOf(event.name), done: false, ok: true })
        statusText.value = `正在${labelOf(event.name)}`
        break
      case 'tool_end': {
        const step = [...current.steps].reverse().find((item) => item.name === event.name && !item.done)
        if (step) {
          step.done = true
          step.ok = event.ok !== false
        }
        break
      }
      case 'token':
        current.pending = false
        current.content += event.content || ''
        break
      case 'done':
        current.pending = false
        current.content = event.answer || current.content
        if (event.plan_proposal) current.planProposal = event.plan_proposal
        statusText.value = ''
        // 新会话在 done 事件里拿到后端创建的 ID；已有会话保持同一个 ID
        if (event.conversation_id != null) {
          conversationId.value = event.conversation_id
          loadConversations()
        }
        break
      case 'error':
        current.pending = false
        current.error = event.message || '对话失败'
        statusText.value = ''
        break
      default:
        break
    }
    scrollToBottom()
  }, controller.signal)
    .catch((error) => {
      if (error.name === 'AbortError') {
        current.pending = false
        current.error = '已停止回答'
      } else {
        current.pending = false
        current.error = error.message || '对话失败，请稍后重试'
      }
    })
    .finally(() => {
      streaming.value = false
      statusText.value = ''
      controller = null
      scrollToBottom()
    })
}

function handleStop() {
  if (controller) controller.abort()
}

onMounted(async () => {
  await loadConversations()
  // 进入页面时打开最近一次会话，没有会话时停留在新会话
  if (conversations.value.length) {
    await openConversation(conversations.value[0])
  }
})

onBeforeUnmount(() => {
  if (controller) controller.abort()
})
</script>

<style scoped>
.chat-page {
  height: calc(100vh - 100px);
  display: flex;
}
.conv-card {
  width: 240px;
  margin-right: 12px;
  display: flex;
  flex-direction: column;
}
.conv-card :deep(.el-card__body) {
  flex: 1;
  overflow-y: auto;
  padding: 0;
}
.conv-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.conv-heading {
  font-size: 15px;
  font-weight: bold;
}
.conv-list {
  padding: 8px;
}
.conv-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 8px 10px;
  margin-bottom: 4px;
  border-radius: 6px;
  cursor: pointer;
}
.conv-item:hover {
  background-color: #f5f7fa;
}
.conv-item.active {
  background-color: #ecf5ff;
}
.conv-info {
  flex: 1;
  min-width: 0;
}
.conv-title {
  overflow: hidden;
  font-size: 13px;
  color: #303133;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.conv-meta {
  margin-top: 2px;
  font-size: 11px;
  color: #909399;
}
.conv-delete {
  visibility: hidden;
}
.conv-item:hover .conv-delete,
.conv-item.active .conv-delete {
  visibility: visible;
}
.conv-empty {
  padding: 16px 8px;
  font-size: 12px;
  color: #909399;
  text-align: center;
}
.chat-card {
  flex: 1;
  display: flex;
  flex-direction: column;
}
.chat-card :deep(.el-card__body) {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.chat-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.chat-title {
  overflow: hidden;
  font-size: 16px;
  font-weight: bold;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chat-body {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
  background-color: #fafbfc;
}
.chat-row {
  display: flex;
  flex-direction: column;
  margin-bottom: 14px;
}
.chat-row.user {
  align-items: flex-end;
}
.chat-row.assistant {
  align-items: flex-start;
}
.bubble {
  max-width: 76%;
  padding: 10px 14px;
  border-radius: 8px;
  line-height: 1.7;
  word-break: break-word;
}
.bubble.user {
  background-color: #409eff;
  color: #fff;
}
.bubble.assistant {
  background-color: #fff;
  border: 1px solid #ebeef5;
}
.plain {
  white-space: pre-wrap;
}
.pending {
  color: #909399;
}
.steps {
  margin-top: 6px;
  padding: 8px 12px;
  border-radius: 8px;
  background-color: #f4f6f8;
  font-size: 12px;
  color: #606266;
}
.step + .step {
  margin-top: 4px;
}
.step-state {
  margin-left: 8px;
}
.step-state.doing {
  color: #e6a23c;
}
.step-state.ok {
  color: #67c23a;
}
.step-state.fail {
  color: #f56c6c;
}
.bubble-error {
  margin-top: 6px;
  font-size: 12px;
  color: #f56c6c;
}
.proposal-card {
  max-width: 76%;
  margin-top: 8px;
  padding: 10px 12px;
  border: 1px solid #d9ecff;
  border-radius: 8px;
  background-color: #f4f9ff;
}
.proposal-tasks {
  margin-top: 6px;
  font-size: 12px;
  color: #909399;
}
.proposal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  font-weight: bold;
  color: #303133;
}
.proposal-status {
  font-size: 12px;
  font-weight: normal;
  color: #e6a23c;
}
.proposal-status.confirmed {
  color: #67c23a;
}
.proposal-status.cancelled {
  color: #909399;
}
.proposal-preview {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.6;
  color: #606266;
  word-break: break-word;
}
.proposal-actions {
  margin-top: 8px;
  display: flex;
  gap: 8px;
}
.chat-footer {
  padding: 12px 16px;
  border-top: 1px solid #ebeef5;
}
.status {
  margin-bottom: 6px;
  font-size: 12px;
  color: #909399;
}
.actions {
  margin-top: 8px;
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.markdown :deep(p) {
  margin: 0 0 8px;
}
.markdown :deep(p:last-child) {
  margin-bottom: 0;
}
.markdown :deep(ul),
.markdown :deep(ol) {
  margin: 0 0 8px;
  padding-left: 20px;
  list-style: disc;
}
.markdown :deep(code) {
  padding: 1px 4px;
  border-radius: 3px;
  background-color: #f4f4f5;
  font-family: Consolas, Monaco, monospace;
}
.markdown :deep(pre) {
  padding: 10px;
  overflow-x: auto;
  border-radius: 6px;
  background-color: #f4f4f5;
}
</style>
