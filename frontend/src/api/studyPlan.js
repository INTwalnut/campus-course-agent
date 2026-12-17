import request from '@/utils/request'

export function listStudyPlans(params = {}) {
  return request({
    url: '/api/study-plans',
    method: 'get',
    params
  })
}

export function createStudyPlan(content) {
  return request({
    url: '/api/study-plans',
    method: 'post',
    data: { content }
  })
}

export function deleteStudyPlan(id) {
  return request({
    url: `/api/study-plans/${id}`,
    method: 'delete'
  })
}

// 确认保存 Agent 生成的待确认计划：确认后才真正写入学习计划
export function confirmStudyPlanProposal(id) {
  return request({
    url: `/api/study-plans/proposals/${id}/confirm`,
    method: 'post'
  })
}

export function cancelStudyPlanProposal(id) {
  return request({
    url: `/api/study-plans/proposals/${id}/cancel`,
    method: 'post'
  })
}

/** 勾选 / 取消勾选学习计划任务 */
export function updateStudyPlanTask(taskId, done) {
  return request({
    url: `/api/study-plans/tasks/${taskId}`,
    method: 'patch',
    data: { done }
  })
}

/** 本周学习任务完成率统计（默认当前周，可传 date 指定本周内任意一天） */
export function getWeeklyStats(params = {}) {
  return request({
    url: '/api/study-plans/weekly-stats',
    method: 'get',
    params
  })
}
