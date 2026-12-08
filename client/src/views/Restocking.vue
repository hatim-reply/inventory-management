<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div v-if="placedOrder" class="success-banner">
        <strong>{{ t('restocking.orderPlaced', { orderNumber: placedOrder.order_number }) }}</strong>
        <span>
          {{ t('restocking.orderSummary', {
            total: formatMoney(placedOrder.total_cost, 2),
            date: formatDate(placedOrder.expected_delivery)
          }) }}
        </span>
        <router-link to="/orders">{{ t('restocking.viewOrders') }}</router-link>
      </div>
      <div v-if="submitError" class="error">{{ submitError }}</div>

      <div class="card budget-card">
        <div class="budget-row">
          <label for="budget-slider" class="stat-label">{{ t('restocking.budget') }}</label>
          <input
            id="budget-slider"
            v-model.number="budget"
            type="range"
            min="0"
            :max="maxBudget"
            step="500"
            class="budget-slider"
          />
          <span class="budget-value">{{ formatMoney(budget) }}</span>
        </div>
        <p class="help-text">{{ t('restocking.budgetHelp') }}</p>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.budget') }}</div>
          <div class="stat-value">{{ formatMoney(budget) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.recommendedTotal') }}</div>
          <div class="stat-value">{{ formatMoney(recommendedTotal, 2) }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.remainingBudget') }}</div>
          <div class="stat-value">{{ formatMoney(remainingBudget, 2) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.longestLeadTime') }}</div>
          <div class="stat-value">{{ t('restocking.days', { count: longestLeadTime }) }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header header-row">
          <h3 class="card-title">{{ t('restocking.recommendations') }} ({{ recommendations.length }})</h3>
          <button
            class="place-order-btn"
            :disabled="recommendations.length === 0 || submitting"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.submitting') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="recommendations.length === 0" class="empty-state">
          {{ t('restocking.empty') }}
        </div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th>{{ t('restocking.table.quantity') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.lineTotal') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="rec in recommendations" :key="rec.item_sku">
                <td><strong>{{ rec.item_sku }}</strong></td>
                <td>{{ translateProductName(rec.item_name) }}</td>
                <td>
                  <span :class="['badge', rec.trend]">{{ t(`trends.${rec.trend}`) }}</span>
                </td>
                <td>
                  <span v-if="rec.partial" class="partial" :title="t('restocking.partialNote')">
                    {{ t('restocking.partialFill', { quantity: rec.quantity, total: rec.forecasted_demand }) }}
                  </span>
                  <span v-else>{{ rec.quantity }}</span>
                </td>
                <td>{{ formatMoney(rec.unit_cost, 2) }}</td>
                <td><strong>{{ formatMoney(rec.line_total, 2) }}</strong></td>
                <td>{{ rec.lead_time_days }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'

// Lower rank = higher priority
const TREND_RANK = { increasing: 0, stable: 1, decreasing: 2 }
const BUDGET_STEP = 500

// Round to cents so client sums match the server's budget check
const round2 = (n) => Math.round(n * 100) / 100

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, currentLocale, translateProductName } = useI18n()

    const loading = ref(true)
    const error = ref(null)
    const forecasts = ref([])
    const budget = ref(0)
    const submitting = ref(false)
    const submitError = ref(null)
    const placedOrder = ref(null)

    // Slider max: full cost of all forecasted quantities, rounded up to the next step
    const maxBudget = computed(() => {
      const total = forecasts.value.reduce((sum, f) => sum + f.unit_cost * f.forecasted_demand, 0)
      return Math.ceil(total / BUDGET_STEP) * BUDGET_STEP
    })

    const recommendations = computed(() => {
      // Rank: trend first (increasing > stable > decreasing), then largest forecast growth first
      const ranked = [...forecasts.value].sort((a, b) => {
        const byTrend = (TREND_RANK[a.trend] ?? 3) - (TREND_RANK[b.trend] ?? 3)
        if (byTrend !== 0) return byTrend
        return (b.forecasted_demand - b.current_demand) - (a.forecasted_demand - a.current_demand)
      })

      const result = []
      let remaining = round2(budget.value)

      for (const f of ranked) {
        const fullCost = round2(f.unit_cost * f.forecasted_demand)
        if (fullCost <= remaining) {
          // Whole forecasted quantity fits
          result.push({ ...f, quantity: f.forecasted_demand, line_total: fullCost, partial: false })
          remaining = round2(remaining - fullCost)
        } else {
          // First item that does not fit: buy as many whole units as the remainder allows, then stop
          const qty = Math.floor(remaining / f.unit_cost)
          if (qty > 0) {
            const lineTotal = round2(qty * f.unit_cost)
            result.push({ ...f, quantity: qty, line_total: lineTotal, partial: true })
          }
          break
        }
      }
      return result
    })

    const recommendedTotal = computed(() =>
      round2(recommendations.value.reduce((sum, r) => sum + r.line_total, 0))
    )
    const remainingBudget = computed(() => round2(budget.value - recommendedTotal.value))
    const longestLeadTime = computed(() =>
      recommendations.value.reduce((max, r) => Math.max(max, r.lead_time_days), 0)
    )

    const formatMoney = (amount, decimals = 0) =>
      formatCurrencyWithDecimals(amount, currentCurrency.value, decimals)

    const formatDate = (dateString) => {
      const d = new Date(dateString)
      if (isNaN(d.getTime())) return dateString
      return d.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
        year: 'numeric', month: 'short', day: 'numeric'
      })
    }

    const loadForecasts = async () => {
      try {
        loading.value = true
        forecasts.value = await api.getDemandForecasts()
        // Default to 50% of max, snapped to the slider step
        budget.value = Math.round((maxBudget.value / 2) / BUDGET_STEP) * BUDGET_STEP
      } catch (err) {
        error.value = t('restocking.loadFailed') + ': ' + err.message
      } finally {
        loading.value = false
      }
    }

    const placeOrder = async () => {
      if (recommendations.value.length === 0 || submitting.value) return
      submitting.value = true
      submitError.value = null
      placedOrder.value = null
      try {
        // Server recomputes prices from its own data; we only send SKUs and quantities
        placedOrder.value = await api.createRestockingOrder({
          budget: budget.value,
          items: recommendations.value.map(r => ({ sku: r.item_sku, quantity: r.quantity }))
        })
      } catch (err) {
        submitError.value = err.response?.data?.detail || t('restocking.orderFailed')
      } finally {
        submitting.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t,
      loading,
      error,
      budget,
      maxBudget,
      recommendations,
      recommendedTotal,
      remainingBudget,
      longestLeadTime,
      submitting,
      submitError,
      placedOrder,
      formatMoney,
      formatDate,
      placeOrder,
      translateProductName
    }
  }
}
</script>

<style scoped>
.budget-card {
  padding: 1.25rem;
  margin-bottom: 1.5rem;
}

.budget-row {
  display: flex;
  align-items: center;
  gap: 1rem;
}

.budget-row .stat-label {
  margin-bottom: 0;
}

.budget-slider {
  flex: 1;
  accent-color: #2563eb;
}

.budget-value {
  font-size: 1.25rem;
  font-weight: 700;
  color: #0f172a;
  min-width: 110px;
  text-align: right;
}

.help-text {
  margin: 0.75rem 0 0;
  color: #64748b;
  font-size: 0.875rem;
}

.header-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.place-order-btn {
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 6px;
  padding: 0.5rem 1.25rem;
  font-weight: 600;
  cursor: pointer;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: #64748b;
}

.partial {
  color: #92400e;
  font-weight: 600;
}

.success-banner {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 1rem;
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
  padding: 1rem;
  border-radius: 8px;
  margin-bottom: 1rem;
  font-size: 0.938rem;
}

.success-banner a {
  color: #1e40af;
  font-weight: 600;
  margin-left: auto;
}
</style>
