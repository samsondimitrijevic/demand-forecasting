terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = "eu-north-1"
}

resource "aws_ecr_repository" "api" {
  name         = "price-forecast-api"
  force_delete = true
}

variable "db_password" {
  type      = string
  sensitive = true
}

variable "my_ip" {
  type = string
}

resource "aws_security_group" "db" {
  name = "energy-db-sg"

  ingress {
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = ["${var.my_ip}/32"]
  }
  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.job.id]
  }
}

resource "aws_db_instance" "energy" {
  identifier             = "energy-db"
  engine                 = "postgres"
  instance_class         = "db.t4g.micro"
  allocated_storage      = 20
  db_name                = "energy"
  username               = "postgres"
  password               = var.db_password
  publicly_accessible    = true
  vpc_security_group_ids = [aws_security_group.db.id]
  skip_final_snapshot    = true
}

output "db_address" {
  value = aws_db_instance.energy.address
}

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
}

resource "aws_security_group" "job" {
  name   = "daily-job-sg"
  vpc_id = data.aws_vpc.default.id

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_ssm_parameter" "db_password" {
  name  = "/energy/db_password"
  type  = "SecureString"
  value = var.db_password
}

resource "aws_cloudwatch_log_group" "job" {
  name              = "/ecs/daily-job"
  retention_in_days = 14
}

resource "aws_iam_role" "task_execution" {
  name = "daily-job-execution"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "task_execution" {
  role       = aws_iam_role.task_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "read_password" {
  role = aws_iam_role.task_execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "ssm:GetParameters"
      Resource = aws_ssm_parameter.db_password.arn
    }]
  })
}

resource "aws_ecs_cluster" "main" {
  name = "energy"
}

resource "aws_ecs_task_definition" "daily" {
  family                   = "daily-forecast"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 1024
  memory                   = 2048
  execution_role_arn       = aws_iam_role.task_execution.arn
  container_definitions = jsonencode([{
    name        = "daily"
    image       = "${aws_ecr_repository.api.repository_url}:latest"
    command     = ["python", "src/daily_run.py"]
    essential   = true
    environment = [{ name = "DB_HOST", value = aws_db_instance.energy.address }]
    secrets     = [{ name = "PGPASSWORD", valueFrom = aws_ssm_parameter.db_password.arn }]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.job.name
        "awslogs-region"        = "eu-north-1"
        "awslogs-stream-prefix" = "daily"
      }
    }
  }])
}

resource "aws_iam_role" "scheduler" {
  name = "daily-job-scheduler"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "scheduler.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "scheduler_run_task" {
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "ecs:RunTask"
        Resource = "${aws_ecs_task_definition.daily.arn_without_revision}:*"
      },
      {
        Effect   = "Allow"
        Action   = "iam:PassRole"
        Resource = aws_iam_role.task_execution.arn
      }
    ]
  })
}

resource "aws_scheduler_schedule" "daily" {
  name                         = "daily-forecast"
  schedule_expression          = "cron(0 10 * * ? *)"
  schedule_expression_timezone = "Europe/Zurich"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_ecs_cluster.main.arn
    role_arn = aws_iam_role.scheduler.arn

    ecs_parameters {
      task_definition_arn = aws_ecs_task_definition.daily.arn
      launch_type         = "FARGATE"

      network_configuration {
        subnets          = data.aws_subnets.default.ids
        security_groups  = [aws_security_group.job.id]
        assign_public_ip = true
      }
    }
  }
}

output "first_subnet" {
  value = data.aws_subnets.default.ids[0]
}

output "job_sg" {
  value = aws_security_group.job.id
}

variable "alert_email" {
  type = string
}

resource "aws_sns_topic" "alerts" {
  name = "forecast-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_cloudwatch_log_metric_filter" "problems" {
  name           = "job-problems"
  log_group_name = aws_cloudwatch_log_group.job.name
  pattern        = "?ALERT ?Traceback"

  metric_transformation {
    name      = "JobProblems"
    namespace = "Forecast"
    value     = "1"
  }
}

resource "aws_cloudwatch_log_metric_filter" "success" {
  name           = "job-success"
  log_group_name = aws_cloudwatch_log_group.job.name
  pattern        = "\"Forecast for\""

  metric_transformation {
    name      = "JobSuccess"
    namespace = "Forecast"
    value     = "1"
  }
}

resource "aws_cloudwatch_metric_alarm" "problems" {
  alarm_name          = "forecast-job-problem"
  namespace           = "Forecast"
  metric_name         = "JobProblems"
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "missing_run" {
  alarm_name          = "forecast-job-did-not-run"
  namespace           = "Forecast"
  metric_name         = "JobSuccess"
  statistic           = "Sum"
  period              = 86400
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}