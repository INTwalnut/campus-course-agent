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
