-- 校园课程智能助手：完整表结构
-- 说明：项目启动时 Base.metadata.create_all 也会自动建表；
--       本文件便于手工初始化或对照检查，直接整段执行即可。
--       已有数据库的增量结构变更见 backend/alembic/versions/（alembic upgrade head）。

SET NAMES utf8mb4;
CREATE TABLE users (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	username VARCHAR(50) NOT NULL COMMENT '账号', 
	password VARCHAR(255) NOT NULL COMMENT '密码', 
	name VARCHAR(50) NOT NULL COMMENT '名称', 
	`role` VARCHAR(50) NOT NULL COMMENT '角色：student-学生，admin-管理员', 
	email VARCHAR(50) COMMENT '邮箱', 
	phone VARCHAR(50) COMMENT '手机号', 
	avatar VARCHAR(50) COMMENT '头像', 
	status INTEGER NOT NULL COMMENT '状态：0-禁用，1-正常', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	UNIQUE (username)
)COMMENT='用户信息表';

CREATE TABLE course (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL COMMENT '课程名称', 
	code VARCHAR(50) NOT NULL COMMENT '课程代码', 
	description VARCHAR(255) COMMENT '课程描述', 
	status INTEGER NOT NULL COMMENT '状态：0-禁用，1-正常', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	UNIQUE (name), 
	UNIQUE (code)
)COMMENT='课程信息表';

CREATE TABLE schedules (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '学生ID', 
	class_date DATE NOT NULL COMMENT '上课日期', 
	period VARCHAR(50) NOT NULL COMMENT '节次', 
	course_id INTEGER NOT NULL COMMENT '课程ID', 
	location VARCHAR(100) COMMENT '地点', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id), 
	FOREIGN KEY(course_id) REFERENCES course (id)
)COMMENT='课表信息';

CREATE TABLE study_plans (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '用户ID', 
	content TEXT NOT NULL COMMENT '计划内容', 
	turn_id VARCHAR(32) COMMENT 'Agent 轮次ID（手工保存为空）', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_study_plans_user_turn UNIQUE (user_id, turn_id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
)COMMENT='学习计划';

CREATE TABLE vector_cleanup_tasks (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	doc_id INTEGER NOT NULL COMMENT '待清理的文档ID', 
	original_name VARCHAR(255) NOT NULL COMMENT '原始文件名（便于排查）', 
	attempts INTEGER NOT NULL COMMENT '已尝试清理次数', 
	last_error VARCHAR(500) COMMENT '最近一次失败原因', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	UNIQUE (doc_id)
)COMMENT='向量待清理任务';

CREATE TABLE kb_documents (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	original_name VARCHAR(255) NOT NULL COMMENT '原始文件名', 
	disk_name VARCHAR(255) NOT NULL COMMENT '磁盘文件名', 
	rel_path VARCHAR(512) NOT NULL COMMENT '相对 data/kb 的路径', 
	size INTEGER NOT NULL COMMENT '文件大小（字节）', 
	ext VARCHAR(20) NOT NULL COMMENT '文件后缀，小写含点', 
	ingested BOOL NOT NULL COMMENT '是否已写入共享向量库', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	UNIQUE (original_name)
)COMMENT='知识库文档';

-- ----------------------------
-- 演示数据（可选）：管理员与两名学生、两门课程、几条课表
-- 演示账号：admin/admin（管理员）、aaa/123、bbb/123（学生），正式使用请自行修改
-- ----------------------------
INSERT IGNORE INTO `users` (`id`, `username`, `password`, `name`, `role`, `email`, `phone`, `avatar`, `status`, `create_time`, `update_time`) VALUES
(1, 'admin', '$2b$12$ypJClLKejFCsyn2eltOco.YAmXory0HFjh7E/oHu9MBzDZZ6wYSSi', '管理员', 'admin', 'admin@system.cn', '13988776699', NULL, 1, NOW(), NOW()),
(2, 'aaa', '$2a$10$phJ2k4sP5.c7T/LuXwzyTu/AlbbOFXblsAZEW6mIfh3koVxQ3Hhny', '小白', 'student', 'xiaobai@qq.com', '13899776688', NULL, 1, NOW(), NOW()),
(3, 'bbb', '$2a$10$blJ4Qgbaqxm5jmUAWvuiRuKy/FiqbmFv.n1i0noM3pxUZrYhd2HNK', '小黑', 'student', 'xiaohei@163.com', '13799886699', NULL, 1, NOW(), NOW());

INSERT IGNORE INTO `course` (`id`, `name`, `code`, `description`, `status`, `create_time`, `update_time`) VALUES
(1, '数据库原理', 'CS101', '关系模型、SQL、事务与索引', 1, NOW(), NOW()),
(2, '数据结构', 'CS102', '线性表、树、图与常用排序算法', 1, NOW(), NOW());

-- 课表日期请按实际演示日期调整，下面的日期用于演示“明天有什么课”
INSERT IGNORE INTO `schedules` (`id`, `user_id`, `class_date`, `period`, `course_id`, `location`, `create_time`, `update_time`) VALUES
(1, 2, '2026-12-15', '第1-2节', 1, '实验楼A301', NOW(), NOW()),
(2, 2, '2026-12-16', '第3-4节', 2, '教学楼B205', NOW(), NOW()),
(3, 3, '2026-12-15', '第5-6节', 2, '教学楼B205', NOW(), NOW());
