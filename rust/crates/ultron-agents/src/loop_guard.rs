//! Loop guard — detect and prevent agent loops.

use sha2::{Digest, Sha256};
use std::collections::{HashMap, VecDeque};

pub struct LoopGuard {
    /// Call counts keyed by the SHA-256 of (tool, arguments).
    call_counts: HashMap<String, usize>,
    recent_calls: VecDeque<String>,
    poll_counts: HashMap<String, usize>,
    poll_budget: usize,
    max_identical: usize,
    max_ping_pong: usize,
}

impl LoopGuard {
    pub fn new(max_identical: usize, max_ping_pong: usize, poll_budget: usize) -> Self {
        Self {
            call_counts: HashMap::new(),
            recent_calls: VecDeque::new(),
            poll_counts: HashMap::new(),
            poll_budget,
            max_identical,
            max_ping_pong,
        }
    }

    /// Check a tool call for loop patterns. Returns an error message if a loop is detected.
    pub fn check(&mut self, tool_name: &str, arguments: &str) -> Option<String> {
        let hash = self.hash_call(tool_name, arguments);

        let count = self.call_counts.entry(hash).or_insert(0);
        *count += 1;
        if *count > self.max_identical {
            return Some(format!(
                "Loop detected: identical call to '{tool_name}' repeated {count} times (max {}).",
                self.max_identical
            ));
        }

        // Check the per-tool poll budget.
        let count = self.poll_counts.entry(tool_name.to_string()).or_insert(0);
        *count += 1;
        if *count > self.poll_budget {
            return Some(format!(
                "Poll budget exceeded for '{tool_name}': {count} calls made (budget: {})",
                self.poll_budget
            ));
        }

        // Check ping-pong pattern (A-B-A-B)
        self.recent_calls.push_back(tool_name.to_string());
        if self.recent_calls.len() > self.max_ping_pong * 2 {
            self.recent_calls.pop_front();
        }

        if self.recent_calls.len() >= 4 {
            let len = self.recent_calls.len();
            let calls: Vec<&String> = self.recent_calls.iter().collect();
            if len >= 4
                && calls[len - 1] == calls[len - 3]
                && calls[len - 2] == calls[len - 4]
                && calls[len - 1] != calls[len - 2]
            {
                return Some(format!(
                    "Ping-pong loop detected between '{}' and '{}'",
                    calls[len - 1],
                    calls[len - 2]
                ));
            }
        }

        None
    }

    pub fn reset(&mut self) {
        self.call_counts.clear();
        self.recent_calls.clear();
        self.poll_counts.clear();
    }

    fn hash_call(&self, tool_name: &str, arguments: &str) -> String {
        let mut hasher = Sha256::new();
        hasher.update(tool_name.as_bytes());
        hasher.update(b"|");
        hasher.update(arguments.as_bytes());
        let digest = hasher.finalize();
        let mut encoded = String::with_capacity(digest.len() * 2);
        const HEX: &[u8; 16] = b"0123456789abcdef";
        for byte in digest.iter().copied() {
            encoded.push(HEX[(byte >> 4) as usize] as char);
            encoded.push(HEX[(byte & 0x0f) as usize] as char);
        }
        encoded
    }
}

impl Default for LoopGuard {
    fn default() -> Self {
        Self::new(50, 4, 100)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_identical_call_detection() {
        let mut guard = LoopGuard::default();
        // Default is max_identical = 50: calls 1..=50 are allowed, the 51st is
        // a loop. The old assertion expected a block on the second call, which
        // was the off-by-one bug.
        assert!(guard.check("calc", r#"{"expr":"2+2"}"#).is_none());
        assert!(guard.check("calc", r#"{"expr":"2+2"}"#).is_none());
        for _ in 0..48 {
            assert!(guard.check("calc", r#"{"expr":"2+2"}"#).is_none());
        }
        let blocked = guard.check("calc", r#"{"expr":"2+2"}"#).expect("51st call blocked");
        assert!(blocked.contains("repeated 51 times"));
    }

    #[test]
    fn test_different_calls_ok() {
        let mut guard = LoopGuard::default();
        assert!(guard.check("calc", r#"{"expr":"2+2"}"#).is_none());
        assert!(guard.check("calc", r#"{"expr":"3+3"}"#).is_none());
    }

    #[test]
    fn test_ping_pong_detection() {
        let mut guard = LoopGuard::new(100, 4, 100);
        assert!(guard.check("tool_a", "1").is_none());
        assert!(guard.check("tool_b", "2").is_none());
        assert!(guard.check("tool_a", "3").is_none());
        let result = guard.check("tool_b", "4");
        assert!(result.is_some());
        assert!(result.unwrap().contains("Ping-pong"));
    }

    #[test]
    fn test_poll_budget_is_per_tool() {
        let mut guard = LoopGuard::new(1000, 100, 3);
        for i in 0..3 {
            assert!(
                guard.check("timer_poll", &format!("n={i}")).is_none(),
                "timer_poll call {i} should be allowed"
            );
        }
        assert!(guard.check("timer_poll", "n=3").is_some());

        // A second polling tool must start with a clean budget.
        for i in 0..3 {
            assert!(
                guard.check("sensor_poll", &format!("n={i}")).is_none(),
                "sensor_poll call {i} should be allowed"
            );
        }
        assert!(guard.check("sensor_poll", "n=3").is_some());
    }

    #[test]
    fn test_reset_clears_both_counters() {
        let mut guard = LoopGuard::new(2, 4, 2);
        for _ in 0..2 {
            assert!(guard.check("a", "1").is_none());
        }
        assert!(guard.check("a", "1").is_some());
        for i in 0..2 {
            assert!(guard.check("b", &format!("n={i}")).is_none());
        }
        guard.reset();
        assert!(guard.check("a", "1").is_none());
        assert!(guard.check("b", "n=0").is_none());
    }
}
