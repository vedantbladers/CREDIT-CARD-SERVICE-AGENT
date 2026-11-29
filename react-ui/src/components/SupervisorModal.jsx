import React, { useState, useEffect } from 'react';
import {
  ShieldAlert,
  CheckCircle2,
  XCircle,
  Clock,
  RefreshCw,
  X,
  FileText,
  UserCheck,
  AlertTriangle,
  ArrowRight,
  TrendingUp,
} from 'lucide-react';
import { getEscalations, resolveEscalation } from '../services/api';

export default function SupervisorModal({ isOpen, onClose, onEscalationResolved }) {
  const [escalations, setEscalations] = useState([]);
  const [filter, setFilter] = useState('all');
  const [loading, setLoading] = useState(false);
  const [actionLoadingId, setActionLoadingId] = useState(null);
  const [supervisorNotes, setSupervisorNotes] = useState({});
  const [feedbackMsg, setFeedbackMsg] = useState(null);

  const fetchQueue = async () => {
    setLoading(true);
    try {
      const data = await getEscalations(filter);
      setEscalations(data.escalations || []);
    } catch (err) {
      console.error('Failed to load escalations:', err);
      setFeedbackMsg({ type: 'error', text: 'Failed to fetch escalation tickets from gateway.' });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (isOpen) {
      fetchQueue();
    }
  }, [isOpen, filter]);

  if (!isOpen) return null;

  const handleResolve = async (escalationId, action) => {
    setActionLoadingId(escalationId);
    setFeedbackMsg(null);
    const notes = supervisorNotes[escalationId] || '';

    try {
      const result = await resolveEscalation(escalationId, action, 'Senior Supervisor', notes);
      setFeedbackMsg({
        type: 'success',
        text: `Docket #${escalationId} marked ${action}. ${
          action === 'APPROVED' ? 'Underlying ACID database mutation executed.' : 'Action rejected.'
        }`,
      });
      // Refresh list
      await fetchQueue();
      if (onEscalationResolved) {
        onEscalationResolved(result);
      }
    } catch (err) {
      console.error('Resolution failed:', err);
      setFeedbackMsg({
        type: 'error',
        text: err.message || 'Failed to submit supervisor decision.',
      });
    } finally {
      setActionLoadingId(null);
    }
  };

  const pendingCount = escalations.filter((e) => e.status === 'pending').length;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm animate-fadeIn">
      <div className="bg-[#111622] border border-gray-800 rounded-2xl w-full max-w-4xl max-h-[90vh] flex flex-col shadow-2xl overflow-hidden">
        {/* Modal Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-gray-800/80 bg-[#161c2d]">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-400">
              <ShieldAlert className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-lg font-bold text-white tracking-wide">
                  HITL Supervisory Escalations Queue
                </h2>
                <span className="px-2 py-0.5 text-xs font-semibold rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/30">
                  {pendingCount} Pending
                </span>
              </div>
              <p className="text-xs text-gray-400">
                Deterministic policy exception triage • Multi-tier Underwriter & Fraud Desk
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={fetchQueue}
              disabled={loading}
              className="p-2 text-gray-400 hover:text-white rounded-lg hover:bg-gray-800/60 transition-colors"
              title="Refresh Queue"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin text-cyan-400' : ''}`} />
            </button>
            <button
              onClick={onClose}
              className="p-2 text-gray-400 hover:text-white rounded-lg hover:bg-gray-800/60 transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Filter Bar & Feedback Banner */}
        <div className="px-6 py-3 border-b border-gray-800 bg-[#0d121c] flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-1.5 bg-[#141926] p-1 rounded-lg border border-gray-800">
            {['all', 'pending', 'approved', 'rejected'].map((tab) => (
              <button
                key={tab}
                onClick={() => setFilter(tab)}
                className={`px-3 py-1 text-xs font-medium rounded-md capitalize transition-colors ${
                  filter === tab
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'text-gray-400 hover:text-gray-200'
                }`}
              >
                {tab}
              </button>
            ))}
          </div>

          {feedbackMsg && (
            <div
              className={`px-3 py-1 rounded-lg text-xs font-medium flex items-center gap-1.5 ${
                feedbackMsg.type === 'success'
                  ? 'bg-emerald-500/10 border border-emerald-500/30 text-emerald-300'
                  : 'bg-rose-500/10 border border-rose-500/30 text-rose-300'
              }`}
            >
              {feedbackMsg.type === 'success' ? (
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
              ) : (
                <AlertTriangle className="w-3.5 h-3.5 text-rose-400" />
              )}
              {feedbackMsg.text}
            </div>
          )}
        </div>

        {/* Tickets List */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {loading && escalations.length === 0 ? (
            <div className="py-12 text-center text-gray-400 text-sm">
              <RefreshCw className="w-6 h-6 animate-spin mx-auto mb-2 text-cyan-400" />
              Loading supervisory queue from PostgreSQL...
            </div>
          ) : escalations.length === 0 ? (
            <div className="py-12 text-center text-gray-400 text-sm border border-dashed border-gray-800 rounded-xl">
              <CheckCircle2 className="w-8 h-8 text-emerald-400/60 mx-auto mb-2" />
              <p className="font-medium text-gray-300">No escalation dockets found.</p>
              <p className="text-xs text-gray-500 mt-1">
                Trigger an escalation by requesting a credit limit increase of 20–50%, a fee waiver &gt; $150, or a dispute &gt; $500.
              </p>
            </div>
          ) : (
            escalations.map((esc) => {
              const isPending = esc.status === 'pending';
              const isApproved = esc.status === 'approved';
              const isRejected = esc.status === 'rejected';

              return (
                <div
                  key={esc.escalation_id}
                  className="bg-[#141b29] border border-gray-800/90 rounded-xl p-5 hover:border-gray-700/80 transition-all shadow-sm"
                >
                  <div className="flex items-start justify-between gap-4 mb-3">
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-mono text-xs font-semibold text-cyan-400 bg-cyan-950/40 px-2.5 py-0.5 rounded border border-cyan-800/40">
                          #{esc.escalation_id}
                        </span>
                        <span className="font-semibold text-white text-sm">
                          Account: {esc.account_number}
                        </span>
                        <span className="text-xs text-gray-400 font-mono">
                          • {esc.intent}
                        </span>
                      </div>
                      <div className="text-xs text-gray-400 mt-1 flex items-center gap-1.5">
                        <Clock className="w-3.5 h-3.5 text-gray-500" />
                        <span>Submitted: {esc.created_at ? new Date(esc.created_at).toLocaleString() : 'Just now'}</span>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      {isPending && (
                        <span className="flex items-center gap-1 px-2.5 py-1 text-xs font-semibold rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">
                          <Clock className="w-3 h-3 text-amber-400" /> PENDING REVIEW
                        </span>
                      )}
                      {isApproved && (
                        <span className="flex items-center gap-1 px-2.5 py-1 text-xs font-semibold rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                          <CheckCircle2 className="w-3 h-3 text-emerald-400" /> APPROVED
                        </span>
                      )}
                      {isRejected && (
                        <span className="flex items-center gap-1 px-2.5 py-1 text-xs font-semibold rounded-full bg-rose-500/15 text-rose-300 border border-rose-500/30">
                          <XCircle className="w-3 h-3 text-rose-400" /> REJECTED
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Policy Rule & Justification */}
                  <div className="bg-[#0e1420] border border-gray-800/70 rounded-lg p-3.5 mb-3 text-xs">
                    <div className="flex items-center justify-between text-gray-400 mb-1">
                      <span className="font-semibold text-gray-300 flex items-center gap-1.5">
                        <ShieldAlert className="w-3.5 h-3.5 text-amber-400" />
                        Triggered Policy Rule: <span className="font-mono text-amber-300">{esc.rule_name}</span>
                      </span>
                      {esc.requested_amount !== null && esc.requested_amount !== undefined && (
                        <span className="text-emerald-400 font-semibold font-mono">
                          Requested Amount: ${Number(esc.requested_amount).toLocaleString(undefined, { minimumFractionDigits: 2 })}
                        </span>
                      )}
                    </div>
                    <p className="text-gray-300 mt-1 leading-relaxed">
                      {esc.reason}
                    </p>
                  </div>

                  {/* Actions for Pending Tickets */}
                  {isPending && (
                    <div className="pt-2 border-t border-gray-800/80 flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
                      <input
                        type="text"
                        placeholder="Optional supervisory review notes (e.g. Verified customer KYC, manual approval)..."
                        value={supervisorNotes[esc.escalation_id] || ''}
                        onChange={(e) =>
                          setSupervisorNotes({
                            ...supervisorNotes,
                            [esc.escalation_id]: e.target.value,
                          })
                        }
                        className="flex-1 bg-[#0b0f17] border border-gray-700/60 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-blue-500"
                      />
                      <div className="flex items-center gap-2">
                        <button
                          onClick={() => handleResolve(esc.escalation_id, 'REJECTED')}
                          disabled={actionLoadingId === esc.escalation_id}
                          className="px-3.5 py-1.5 text-xs font-semibold rounded-lg bg-rose-600/20 text-rose-300 border border-rose-500/40 hover:bg-rose-600/30 transition-colors flex items-center gap-1.5 disabled:opacity-50"
                        >
                          <XCircle className="w-3.5 h-3.5" />
                          Reject
                        </button>
                        <button
                          onClick={() => handleResolve(esc.escalation_id, 'APPROVED')}
                          disabled={actionLoadingId === esc.escalation_id}
                          className="px-4 py-1.5 text-xs font-semibold rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white transition-colors flex items-center gap-1.5 shadow-sm disabled:opacity-50"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          {actionLoadingId === esc.escalation_id ? 'Executing...' : 'Approve & Execute (ACID)'}
                        </button>
                      </div>
                    </div>
                  )}

                  {/* Resolution Footnote for Resolved Tickets */}
                  {!isPending && (
                    <div className="text-xs text-gray-400 bg-[#0d121c] p-2.5 rounded-lg border border-gray-800 flex items-center justify-between flex-wrap gap-2">
                      <div className="flex items-center gap-2">
                        <UserCheck className="w-3.5 h-3.5 text-cyan-400" />
                        <span>
                          Reviewed by <strong className="text-gray-200">{esc.reviewed_by || 'Supervisor'}</strong>:
                          &nbsp;<span className="italic text-gray-300">"{esc.review_notes || 'No review notes provided.'}"</span>
                        </span>
                      </div>
                      {esc.resolved_at && (
                        <span className="text-gray-500 font-mono text-[11px]">
                          {new Date(esc.resolved_at).toLocaleString()}
                        </span>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>

        {/* Modal Footer */}
        <div className="px-6 py-3.5 border-t border-gray-800 bg-[#161c2d] flex items-center justify-between text-xs text-gray-400">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></span>
            <span>PostgreSQL ACID Orchestration Active • Row-Level Locking Enforced</span>
          </div>
          <button
            onClick={onClose}
            className="px-4 py-1.5 bg-gray-800 hover:bg-gray-700 text-white text-xs font-medium rounded-lg transition-colors"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
