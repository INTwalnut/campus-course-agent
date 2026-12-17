import request from '@/utils/request'

/**
 * 课表查询（按教学班周次规则展开）：
 * 学生查自己；管理员可传 user_id。
 * 传 date 查当天，传 week 查整周，都不传则返回当前周。
 */
export function listSchedulesApi(params = {}) {
  return request({
    url: '/api/schedules',
    method: 'get',
    params
  })
}
