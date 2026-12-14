"""Imports every service model module so SQLModel.metadata knows all tables."""

# fastforge:models
import app.modules.execution.run_service.model
import app.modules.execution.task_service.model
import app.modules.execution.webhook_service.model
