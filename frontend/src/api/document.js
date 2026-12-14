import request from '@/utils/request'

export function listDocumentsApi() {
  return request({
    url: '/api/documents',
    method: 'get'
  })
}

export function uploadDocumentsApi(files) {
  const formData = new FormData()
  // 后端用同一个字段名 files 接收多份文件
  files.forEach((file) => formData.append('files', file))
  return request({
    url: '/api/documents',
    method: 'post',
    data: formData,
    timeout: 120000
  })
}

export function previewDocumentApi(id) {
  return request({
    url: `/api/documents/${id}/preview`,
    method: 'get'
  })
}

export function reingestDocumentApi(id) {
  return request({
    url: `/api/documents/${id}/reingest`,
    method: 'post',
    timeout: 120000
  })
}

export function deleteDocumentApi(id) {
  return request({
    url: `/api/documents/${id}`,
    method: 'delete'
  })
}
