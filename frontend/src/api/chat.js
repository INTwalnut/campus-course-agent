import router from '@/router'
import request from '@/utils/request'
import { getToken, logout } from '@/utils/auth'

// 与 utils/request.js 保持同一套 baseURL 约定，末尾斜杠去掉避免出现 //
const baseURL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')

/** 会话列表：按最近活跃时间倒序 */
export function listConversations(params = {}) {
  return request({
    url: '/api/chat/conversations',
    method: 'get',
    params
  })
}

/** 某个会话的完整消息（服务端历史，按时间顺序） */
export function listConversationMessages(conversationId) {
  return request({
    url: `/api/chat/conversations/${conversationId}/messages`,
    method: 'get'
  })
}

/** 删除自己的某个会话及其消息 */
export function deleteConversation(conversationId) {
  return request({
    url: `/api/chat/conversations/${conversationId}`,
    method: 'delete'
  })
}

/**
 * 流式对话：POST /api/chat/stream
 *
 * EventSource 只支持 GET 且不能带 Authorization 头，所以这里用 fetch
 * 读取 ReadableStream，按 \n\n 拆帧后把每条 data: 的 JSON 交给 onEvent。
 * 历史消息由服务端按 conversation_id 读取，请求体只传当前问题和会话 ID。
 *
 * @param {{question: string, conversation_id?: number}} body
 * @param {(event: object) => void} onEvent 收到 status / tool_start / tool_end / token / done / error
 * @param {AbortSignal} [signal] 用于“停止回答”
 */
export async function streamChat(body, onEvent, signal) {
  const response = await fetch(`${baseURL}/api/chat/stream`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      Authorization: `Bearer ${getToken()}`
    },
    body: JSON.stringify(body),
    signal
  })

  // 流建立之前的失败仍是普通 JSON 响应：401 清登录，其余读后端 message
  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`
    try {
      const data = await response.json()
      if (data?.message) message = data.message
    } catch {
      // 响应体不是 JSON 时保留默认提示
    }
    if (response.status === 401) {
      logout()
      router.push('/login')
    }
    throw new Error(message)
  }

  if (!response.body) {
    throw new Error('当前浏览器不支持流式响应，请更换浏览器')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  for (;;) {
    const { value, done } = await reader.read()
    if (done) break

    // stream: true 让多字节中文被截断时也能正确拼接
    buffer += decoder.decode(value, { stream: true })

    let boundary = buffer.indexOf('\n\n')
    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      const payload = frame
        .split('\n')
        .filter((line) => line.startsWith('data:'))
        .map((line) => line.slice(5).trim()) // 去掉 "data:" 前缀
        .join('\n')

      if (payload) {
        onEvent(JSON.parse(payload))
      }
      boundary = buffer.indexOf('\n\n')
    }
  }
}
