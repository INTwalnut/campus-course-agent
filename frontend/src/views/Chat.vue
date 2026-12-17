<template>
  <div class="chat-page">
    <el-card class="chat-card" :body-style="{ padding: '0' }">
      <template #header>
        <div class="chat-header">
          <div class="chat-title">课程助手</div>
          <el-button link type="primary" :disabled="streaming" @click="clearChat">
            清空对话
          </el-button>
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

import { nextTick, onBeforeUnmount, ref } from 'vue'
import { ElMessage } from 'element-plus'
import DOMPurify from 'dompurify'
import { marked } from 'marked'
import { streamChat } from '@/api/chat'

const WELCOME = '你好，我是校园课程助手。你可以查询自己的课表、提问课程资料，也可以让我制定学习计划；确认后说“保存”，我才会写入学习计划。'

// 工具名 -> 页面上的中文说明，后端只回工具名
const toolLabels = {
  get_my_schedules: '查询我的课表',
  search_course_docs: '检索课程资料',
  save_study_plan: '保存学习计划'
}

const messages = ref([{ role: 'assistant', content: WELCOME, steps: [] }])
const question = ref('')
const streaming = ref(false)
const statusText = ref('')
const scrollRef = ref(null)
// 同一次页面会话复用同一个 conversation_id，后端用它把多轮对话串起来做追踪
const conversationId = ref(createConversationId())

let controller = null

function createConversationId() {
  if (globalThis.crypto?.randomUUID) {
    return globalThis.crypto.randomUUID().replace(/-/g, '')
  }
  return `${Date.now().toString(16)}${Math.random().toString(16).slice(2, 10)}`
}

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

function buildHistory() {
  // 只把文字问答带进历史，处理过程与未完成的回答都不传
  return messages.value
    .filter((item) => item.content && !item.error && !item.pending)
    .slice(-50)
    .map((item) => ({ role: item.role, content: item.content }))
}

function labelOf(name) {
  return toolLabels[name] || name
}

function handleSend() {
  const text = question.value.trim()
  if (!text) {
    ElMessage.warning('请先输入问题')
    return
  }
  if (streaming.value) return

  const history = buildHistory()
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

  streamChat({ question: text, history, conversation_id: conversationId.value }, (event) => {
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
        statusText.value = ''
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

function clearChat() {
  if (streaming.value) return
  messages.value = [{ role: 'assistant', content: WELCOME, steps: [] }]
  conversationId.value = createConversationId()
}

onBeforeUnmount(() => {
  if (controller) controller.abort()
})
</script>

<style scoped>
.chat-page {
  height: calc(100vh - 100px);
  display: flex;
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
  font-size: 16px;
  font-weight: bold;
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
