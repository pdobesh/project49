# Runs with a mocked provider: no AWS credentials, no network calls to AWS. CI runs it on every PR.

mock_provider "aws" {
  override_data {
    target = data.aws_caller_identity.current
    values = { account_id = "111122223333" }
  }
}

variables {
  breakglass_principal_arns = ["arn:aws:iam::111122223333:user/admin"]
}

run "test_hook_starts_off" {
  command = plan

  assert {
    condition     = aws_ssm_parameter.tool_fault.name == "/rl/drill/tool-fault"
    error_message = "The test hook is /rl/drill/tool-fault (decision L1)."
  }
  assert {
    condition     = aws_ssm_parameter.tool_fault.type == "String"
    error_message = "The test hook is a plain String: it holds no secret, and every reader can parse it."
  }
  assert {
    condition     = aws_ssm_parameter.tool_fault.insecure_value == "off"
    error_message = "The test hook must be created switched off."
  }
  assert {
    condition     = output.tool_fault_parameter_arn == "arn:aws:ssm:eu-north-1:111122223333:parameter/rl/drill/tool-fault"
    error_message = "The ARN used in the bootstrap statements must be the parameter's real ARN."
  }
}

run "quarantine_denies_exactly_model_and_gateway" {
  command = plan

  assert {
    condition     = aws_iam_policy.quarantine.name == "rl-quarantine" && aws_iam_policy.quarantine.path == "/rl/"
    error_message = "The policy is /rl/rl-quarantine; the break-glass condition depends on that ARN."
  }
  assert {
    condition     = alltrue([for s in jsondecode(aws_iam_policy.quarantine.policy).Statement : s.Effect == "Deny"])
    error_message = "rl-quarantine may only deny. An Allow in it would widen the agent role."
  }
  assert {
    condition = toset(flatten([for s in jsondecode(aws_iam_policy.quarantine.policy).Statement : s.Action])) == toset([
      "bedrock:InvokeModel*",
      "bedrock-agentcore:InvokeGateway",
    ])
    error_message = "rl-quarantine denies model calls and gateway calls, nothing else: logs, traces and metrics keep working."
  }
  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_policy.quarantine.policy).Statement :
      length(setsubtract(keys(s), ["Sid", "Effect", "Action", "Resource"])) == 0 && s.Resource == "*"
    ])
    error_message = "No NotAction, NotResource or Condition: the quarantine applies to every model and every gateway."
  }
}

run "breakglass_toggles_only_quarantine_on_agent" {
  command = plan

  assert {
    condition     = alltrue([for s in jsondecode(aws_iam_role_policy.breakglass.policy).Statement : s.Effect == "Allow" && s.Resource == "arn:aws:iam::111122223333:role/rl-agent"])
    error_message = "Every statement of rl-breakglass is an Allow on the agent role and nothing else."
  }
  assert {
    condition = toset(flatten([for s in jsondecode(aws_iam_role_policy.breakglass.policy).Statement : s.Action])) == toset([
      "iam:AttachRolePolicy",
      "iam:DetachRolePolicy",
      "iam:ListAttachedRolePolicies",
    ])
    error_message = "rl-breakglass may attach, detach and list on the agent role, nothing else."
  }
  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.breakglass.policy).Statement :
      jsonencode(try(s.Condition, null)) == jsonencode({ ArnEquals = { "iam:PolicyARN" = "arn:aws:iam::111122223333:policy/rl/rl-quarantine" } })
      if length(setintersection(toset(s.Action), toset(["iam:AttachRolePolicy", "iam:DetachRolePolicy"]))) > 0
    ])
    error_message = "Attach and detach are limited to rl-quarantine by an ArnEquals condition on iam:PolicyARN."
  }
  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.breakglass.policy).Statement :
      !contains(keys(s), "NotAction") && !contains(keys(s), "NotResource")
    ])
    error_message = "No NotAction or NotResource in rl-breakglass."
  }
}

run "breakglass_trust_and_exclusive_policies" {
  command = plan

  assert {
    condition     = length(jsondecode(aws_iam_role.breakglass.assume_role_policy).Statement) == 1
    error_message = "The trust policy has exactly one statement."
  }
  assert {
    condition     = jsonencode(jsondecode(aws_iam_role.breakglass.assume_role_policy).Statement[0].Principal) == jsonencode({ AWS = ["arn:aws:iam::111122223333:user/admin"] })
    error_message = "The trust policy names exactly the principals from breakglass_principal_arns."
  }
  assert {
    condition     = jsondecode(aws_iam_role.breakglass.assume_role_policy).Statement[0].Action == "sts:AssumeRole"
    error_message = "The trust policy may only allow sts:AssumeRole."
  }
  assert {
    condition     = aws_iam_role.breakglass.max_session_duration == 3600
    error_message = "Sessions last at most one hour."
  }
  assert {
    condition     = length(aws_iam_role_policy_attachments_exclusive.breakglass.policy_arns) == 0
    error_message = "No managed policy may be attached to rl-breakglass."
  }
  assert {
    condition     = aws_iam_role_policies_exclusive.breakglass.policy_names == toset(["rl-breakglass"])
    error_message = "The only inline policy of rl-breakglass is rl-breakglass."
  }
}

run "agent_role_path_is_respected" {
  command = plan
  variables {
    agent_role_path = "/rl/"
  }

  assert {
    condition     = alltrue([for s in jsondecode(aws_iam_role_policy.breakglass.policy).Statement : s.Resource == "arn:aws:iam::111122223333:role/rl/rl-agent"])
    error_message = "The agent role ARN carries the role's path."
  }
}

run "bootstrap_statements_are_narrow" {
  command = plan

  assert {
    condition     = jsonencode(jsondecode(output.bootstrap_statements["operator_writes_tool_fault"]).Action) == jsonencode(["ssm:GetParameter", "ssm:PutParameter"])
    error_message = "The operator statement reads and writes the hook, nothing else."
  }
  assert {
    condition     = jsonencode(jsondecode(output.bootstrap_statements["tool_reads_tool_fault"]).Action) == jsonencode(["ssm:GetParameter"])
    error_message = "The tool statement only reads the hook."
  }
  assert {
    condition = alltrue([
      for k in ["operator_writes_tool_fault", "tool_reads_tool_fault"] :
      jsondecode(output.bootstrap_statements[k]).Resource == "arn:aws:ssm:eu-north-1:111122223333:parameter/rl/drill/tool-fault"
    ])
    error_message = "Both hook statements name the one parameter ARN."
  }
  assert {
    condition     = alltrue([for s in jsondecode(output.bootstrap_statements["apply_roles_never_lift_quarantine"]) : s.Effect == "Deny"])
    error_message = "The guard for apply roles only denies."
  }
  assert {
    condition     = jsonencode(jsondecode(output.bootstrap_statements["apply_roles_never_lift_quarantine"])[0].Condition) == jsonencode({ ArnEquals = { "iam:PolicyARN" = "arn:aws:iam::111122223333:policy/rl/rl-quarantine" } })
    error_message = "The detach guard names rl-quarantine by ARN."
  }
}

run "rejects_account_root" {
  command = plan
  variables {
    breakglass_principal_arns = ["arn:aws:iam::111122223333:root"]
  }
  expect_failures = [var.breakglass_principal_arns]
}

run "rejects_wildcard_principal" {
  command = plan
  variables {
    breakglass_principal_arns = ["*"]
  }
  expect_failures = [var.breakglass_principal_arns]
}

run "rejects_empty_principal_list" {
  command = plan
  variables {
    breakglass_principal_arns = []
  }
  expect_failures = [var.breakglass_principal_arns]
}

run "rejects_agent_role_as_breakglass_principal" {
  command = plan
  variables {
    breakglass_principal_arns = ["arn:aws:iam::111122223333:role/rl-agent"]
  }
  expect_failures = [var.breakglass_principal_arns]
}

run "rejects_agent_role_with_path_as_breakglass_principal" {
  command = plan
  variables {
    breakglass_principal_arns = ["arn:aws:iam::111122223333:role/rl/rl-agent"]
  }
  expect_failures = [var.breakglass_principal_arns]
}
