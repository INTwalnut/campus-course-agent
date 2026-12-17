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

CREATE TABLE course_classes (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	course_id INTEGER NOT NULL COMMENT '课程ID', 
	teacher VARCHAR(50) NOT NULL COMMENT '任课教师', 
	weekday INTEGER NOT NULL COMMENT '星期：1-7（周一至周日）', 
	start_period INTEGER NOT NULL COMMENT '开始节次', 
	end_period INTEGER NOT NULL COMMENT '结束节次', 
	start_week INTEGER NOT NULL COMMENT '起始教学周', 
	end_week INTEGER NOT NULL COMMENT '结束教学周', 
	location VARCHAR(100) COMMENT '上课地点', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	FOREIGN KEY(course_id) REFERENCES course (id)
)COMMENT='教学班（周次规则）';

CREATE TABLE student_course_classes (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '学生ID', 
	class_id INTEGER NOT NULL COMMENT '教学班ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_student_course_class_user_class UNIQUE (user_id, class_id), 
	FOREIGN KEY(user_id) REFERENCES users (id), 
	FOREIGN KEY(class_id) REFERENCES course_classes (id) ON DELETE CASCADE
)COMMENT='学生选课关系';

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

CREATE TABLE plan_tasks (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	plan_id INTEGER NOT NULL COMMENT '所属学习计划ID', 
	user_id INTEGER NOT NULL COMMENT '用户ID', 
	task_date DATE NOT NULL COMMENT '任务日期', 
	course_id INTEGER COMMENT '关联课程ID（可为空）', 
	title VARCHAR(255) NOT NULL COMMENT '任务内容', 
	duration_min INTEGER NOT NULL COMMENT '预计时长（分钟）', 
	done BOOL NOT NULL COMMENT '是否完成', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	FOREIGN KEY(plan_id) REFERENCES study_plans (id) ON DELETE CASCADE, 
	FOREIGN KEY(user_id) REFERENCES users (id), 
	FOREIGN KEY(course_id) REFERENCES course (id) ON DELETE SET NULL
)COMMENT='学习计划任务项';
CREATE INDEX ix_plan_tasks_plan_id ON plan_tasks (plan_id);
CREATE INDEX ix_plan_tasks_user_date ON plan_tasks (user_id, task_date);

CREATE TABLE plan_proposals (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '用户ID', 
	turn_id VARCHAR(32) NOT NULL COMMENT '生成该提案的对话轮次ID', 
	content TEXT NOT NULL COMMENT '计划正文', 
	tasks JSON COMMENT '结构化任务草案（日期/课程/时长/内容）', 
	status VARCHAR(16) NOT NULL COMMENT '状态：pending / confirmed / cancelled', 
	plan_id INTEGER COMMENT '确认后生成的学习计划ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_plan_proposals_user_turn UNIQUE (user_id, turn_id), 
	FOREIGN KEY(user_id) REFERENCES users (id), 
	FOREIGN KEY(plan_id) REFERENCES study_plans (id) ON DELETE SET NULL
)COMMENT='待确认的学习计划提案';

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
	status VARCHAR(20) NOT NULL DEFAULT 'pending' COMMENT '入库状态：pending/parsing/embedding/ready/failed', 
	progress INTEGER NOT NULL DEFAULT 0 COMMENT '入库进度（0-100）', 
	error_message VARCHAR(500) COMMENT '入库失败原因', 
	attempts INTEGER NOT NULL DEFAULT 0 COMMENT '已尝试入库次数', 
	worker_token VARCHAR(64) COMMENT '当前领取任务的 worker 令牌', 
	locked_until DATETIME COMMENT '任务租约到期时间', 
	course_id INTEGER COMMENT '关联课程ID（为空表示通用资料）', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	UNIQUE (original_name), 
	FOREIGN KEY(course_id) REFERENCES course (id) ON DELETE SET NULL
)COMMENT='知识库文档';

CREATE TABLE chat_turns (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '用户ID', 
	conversation_id VARCHAR(64) NOT NULL COMMENT '会话ID', 
	turn_id VARCHAR(32) NOT NULL COMMENT '轮次ID', 
	question TEXT NOT NULL COMMENT '用户问题', 
	answer TEXT COMMENT '最终回答（失败时为空）', 
	tools_called JSON COMMENT '本轮调用的工具名（去重，按首次出现顺序）', 
	latency_ms INTEGER NOT NULL COMMENT '整轮耗时（毫秒）', 
	prompt_tokens INTEGER COMMENT '提示词 token 数', 
	completion_tokens INTEGER COMMENT '生成 token 数', 
	status VARCHAR(20) NOT NULL COMMENT '状态：success / error', 
	error_message VARCHAR(500) COMMENT '失败原因', 
	guard_flags VARCHAR(255) COMMENT '安全校验标记（逗号分隔，如未在资料中出现的课程/日期）', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
)COMMENT='对话轮次追踪';
CREATE INDEX ix_chat_turns_user_id ON chat_turns (user_id);
CREATE INDEX ix_chat_turns_conversation_id ON chat_turns (conversation_id);
CREATE INDEX ix_chat_turns_turn_id ON chat_turns (turn_id);
CREATE INDEX ix_chat_turns_status ON chat_turns (status);

CREATE TABLE tool_calls (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	chat_turn_id INTEGER NOT NULL COMMENT '所属对话轮次ID', 
	seq INTEGER NOT NULL COMMENT '本轮内的调用序号（从 0 开始）', 
	tool_name VARCHAR(64) NOT NULL COMMENT '工具名称', 
	args JSON COMMENT '调用参数', 
	ok BOOL NOT NULL COMMENT '工具是否返回成功', 
	latency_ms INTEGER COMMENT '工具调用耗时（毫秒，非流式为空）', 
	error_message VARCHAR(500) COMMENT '工具失败信息', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	FOREIGN KEY(chat_turn_id) REFERENCES chat_turns (id) ON DELETE CASCADE
)COMMENT='工具调用追踪';
CREATE INDEX ix_tool_calls_chat_turn_id ON tool_calls (chat_turn_id);

CREATE TABLE conversations (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '用户ID', 
	title VARCHAR(64) NOT NULL COMMENT '会话标题（取首条问题截断）', 
	summary TEXT COMMENT '更早轮次的摘要', 
	summarized_message_id INTEGER NOT NULL COMMENT '摘要已覆盖到的消息ID（含）', 
	last_active_time DATETIME NOT NULL COMMENT '最近活跃时间', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
)COMMENT='对话会话';
CREATE INDEX ix_conversations_user_active ON conversations (user_id, last_active_time);

CREATE TABLE messages (
	id INTEGER NOT NULL COMMENT '主键ID' AUTO_INCREMENT, 
	conversation_id INTEGER NOT NULL COMMENT '会话ID', 
	role VARCHAR(16) NOT NULL COMMENT '角色：user / assistant', 
	content TEXT NOT NULL COMMENT '消息内容', 
	turn_id VARCHAR(32) COMMENT '对应的对话轮次ID', 
	create_time DATETIME NOT NULL COMMENT '创建时间', 
	update_time DATETIME NOT NULL COMMENT '更新时间', 
	PRIMARY KEY (id), 
	FOREIGN KEY(conversation_id) REFERENCES conversations (id) ON DELETE CASCADE
)COMMENT='对话消息';
CREATE INDEX ix_messages_conversation_id_id ON messages (conversation_id, id);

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

-- 课表演示数据：教学班（周次规则）+ 选课关系
-- 学期起点默认取最近一个 9 月 1 日所在周的周一，可在 backend/.env 用 SEMESTER_START_DATE 调整
INSERT IGNORE INTO `course_classes` (`id`, `course_id`, `teacher`, `weekday`, `start_period`, `end_period`, `start_week`, `end_week`, `location`, `create_time`, `update_time`) VALUES
(1, 1, '张老师', 2, 1, 2, 1, 16, '实验楼A301', NOW(), NOW()),
(2, 2, '李老师', 3, 3, 4, 1, 16, '教学楼B205', NOW(), NOW());

INSERT IGNORE INTO `student_course_classes` (`id`, `user_id`, `class_id`, `create_time`, `update_time`) VALUES
(1, 2, 1, NOW(), NOW()),
(2, 2, 2, NOW(), NOW()),
(3, 3, 2, NOW(), NOW());
