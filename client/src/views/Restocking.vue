<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budgetPlanner') }}</h3>
        </div>

        <div v-if="candidates.length" class="budget-control">
          <label for="budget-slider">{{ t('restocking.availableBudget') }}</label>
          <p>{{ t('restocking.budgetHint') }}</p>
          <div class="budget-value">{{ formatCurrency(budget) }}</div>
          <input
            id="budget-slider"
            type="range"
            v-model.number="budget"
            :min="0"
            :max="maxBudget"
            :step="budgetStep"
            class="budget-slider"
            :aria-label="t('restocking.availableBudget')"
            :aria-valuetext="formatCurrency(budget)"
            :style="{ background: `linear-gradient(to right, #2563eb 0%, #2563eb ${sliderFillPercent}%, #e2e8f0 ${sliderFillPercent}%, #e2e8f0 100%)` }"
          >
          <div class="slider-bounds">
            <span>{{ formatCurrency(0) }}</span>
            <span>{{ t('restocking.fullCoverageCost') }}: {{ formatCurrency(fullCoverageCost) }}</span>
            <span>{{ formatCurrency(maxBudget) }}</span>
          </div>
        </div>
        <div v-else class="empty-state">
          {{ t('restocking.noShortfalls') }}
        </div>
      </div>

      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.availableBudget') }}</div>
          <div class="stat-value">{{ formatCurrency(budget) }}</div>
        </div>
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.recommendedSpend') }}</div>
          <div class="stat-value">{{ formatCurrency(recommendedSpend) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.remainingBudget') }}</div>
          <div class="stat-value">{{ formatCurrency(remainingBudget) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.itemsRecommended') }}</div>
          <div class="stat-value">{{ recommendations.length }} / {{ candidates.length }}</div>
        </div>
      </div>

      <div v-if="submittedOrder" class="submit-success">
        {{ t('restocking.orderPlaced', { orderNumber: submittedOrder.order_number, date: formatDate(submittedOrder.expected_delivery) }) }}
        <router-link to="/orders">{{ t('restocking.viewInOrders') }}</router-link>
      </div>
      <div v-if="submitError" class="error">{{ submitError }}</div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }} ({{ recommendations.length }})</h3>
          <button
            class="place-order-btn"
            :disabled="!recommendations.length || submitting"
            @click="handlePlaceOrder"
          >
            {{ submitting ? t('restocking.placingOrder') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="!recommendations.length" class="empty-state">
          {{ t('restocking.noRecommendations') }}
        </div>
        <div v-else class="table-container">
          <table class="restock-table">
            <thead>
              <tr>
                <th class="col-sku">{{ t('restocking.table.sku') }}</th>
                <th class="col-name">{{ t('restocking.table.itemName') }}</th>
                <th class="col-demand">{{ t('restocking.table.currentDemand') }}</th>
                <th class="col-demand">{{ t('restocking.table.forecastedDemand') }}</th>
                <th class="col-qty">{{ t('restocking.table.suggestedQuantity') }}</th>
                <th class="col-cost">{{ t('restocking.table.unitCost') }}</th>
                <th class="col-cost">{{ t('restocking.table.lineTotal') }}</th>
                <th class="col-lead">{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in recommendations" :key="item.item_sku">
                <td class="col-sku"><strong>{{ item.item_sku }}</strong></td>
                <td class="col-name">{{ item.item_name }}</td>
                <td class="col-demand">{{ item.current_demand }}</td>
                <td class="col-demand">{{ item.forecasted_demand }}</td>
                <td class="col-qty"><strong>{{ item.shortfall }}</strong></td>
                <td class="col-cost">{{ formatCost(item.unit_cost) }}</td>
                <td class="col-cost"><strong>{{ formatCurrency(item.lineTotal) }}</strong></td>
                <td class="col-lead">{{ t('restocking.days', { count: item.lead_time_days }) }}</td>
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
import { formatCurrency as formatCurrencyUtil, formatCurrencyWithDecimals } from '../utils/currency'

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency } = useI18n()

    const formatCurrency = (value) => formatCurrencyUtil(value, currentCurrency.value)
    const formatCost = (value) => formatCurrencyWithDecimals(value, currentCurrency.value, 2)

    const forecasts = ref([])
    const budget = ref(0)
    const loading = ref(true)
    const error = ref(null)
    const submitting = ref(false)
    const submitError = ref(null)
    const submittedOrder = ref(null)

    // Restockable items: positive shortfall only, priced, sorted most-urgent-first
    const candidates = computed(() => forecasts.value
      .map(f => ({ ...f, shortfall: f.forecasted_demand - f.current_demand }))
      .filter(c => c.shortfall > 0)
      .map(c => ({ ...c, lineTotal: Math.round(c.shortfall * c.unit_cost * 100) / 100 }))
      .sort((a, b) => b.shortfall - a.shortfall        // biggest shortfall first
                    || a.lineTotal - b.lineTotal        // cheaper first when equally urgent
                    || a.item_sku.localeCompare(b.item_sku)))  // stable tiebreak

    const fullCoverageCost = computed(() =>
      Math.round(candidates.value.reduce((s, c) => s + c.lineTotal, 0) * 100) / 100)

    // Step is relative to the range's magnitude so it stays sensible if prices change.
    // The `|| 1` guards log10(0) = -Infinity, which would give step 0 and a dead slider.
    const budgetStep = computed(() =>
      10 ** Math.max(0, Math.floor(Math.log10(fullCoverageCost.value || 1)) - 2))

    // Round UP so the far right of the slider always covers every shortfall
    const maxBudget = computed(() =>
      Math.ceil(fullCoverageCost.value / budgetStep.value) * budgetStep.value)

    const recommendations = computed(() => {
      let remaining = budget.value
      const picked = []
      for (const c of candidates.value) {
        if (c.lineTotal <= remaining + 0.005) {   // epsilon: float money comparison
          picked.push(c)
          remaining = Math.round((remaining - c.lineTotal) * 100) / 100
        }
        // Skip and keep scanning -- deliberately NOT `break`, so a cheaper item
        // further down the list can still fit in the leftover budget.
      }
      return picked
    })

    const recommendedSpend = computed(() =>
      Math.round(recommendations.value.reduce((s, c) => s + c.lineTotal, 0) * 100) / 100)
    const remainingBudget = computed(() =>
      Math.round((budget.value - recommendedSpend.value) * 100) / 100)
    const orderLeadTime = computed(() => recommendations.value.length
      ? Math.max(...recommendations.value.map(c => c.lead_time_days)) : 0)

    const sliderFillPercent = computed(() =>
      maxBudget.value ? (budget.value / maxBudget.value) * 100 : 0)

    const loadForecasts = async () => {
      loading.value = true
      error.value = null
      try {
        forecasts.value = await api.getDemandForecasts()
        // Default budget is user state, set once on load - not derived
        budget.value = Math.round(maxBudget.value / 2 / budgetStep.value) * budgetStep.value
      } catch (err) {
        error.value = 'Failed to load demand forecasts: ' + err.message
      } finally {
        loading.value = false
      }
    }

    const formatDate = (dateString) => {
      const date = new Date(dateString)
      if (isNaN(date.getTime())) return dateString
      const locale = currentCurrency.value === 'JPY' ? 'ja-JP' : 'en-US'
      return date.toLocaleDateString(locale, { year: 'numeric', month: 'short', day: 'numeric' })
    }

    const handlePlaceOrder = async () => {
      submitting.value = true
      submitError.value = null
      try {
        submittedOrder.value = await api.createRestockOrder({
          budget: budget.value,
          items: recommendations.value.map(r => ({ item_sku: r.item_sku, quantity: r.shortfall }))
        })
      } catch (err) {
        submitError.value = `${t('restocking.orderFailed')}: ${err.message}`
      } finally {
        submitting.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t,
      currentCurrency,
      loading,
      error,
      forecasts,
      budget,
      candidates,
      fullCoverageCost,
      budgetStep,
      maxBudget,
      recommendations,
      recommendedSpend,
      remainingBudget,
      orderLeadTime,
      sliderFillPercent,
      submitting,
      submitError,
      submittedOrder,
      formatCurrency,
      formatCost,
      formatDate,
      handlePlaceOrder
    }
  }
}
</script>

<style scoped>
.budget-control {
  padding: 0.5rem 0 1rem;
}

.budget-control label {
  font-size: 0.875rem;
  font-weight: 600;
  color: #64748b;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}

.budget-value {
  font-size: 2rem;
  font-weight: 700;
  color: #0f172a;
  margin: 0.5rem 0 1rem;
}

/* Range inputs ship unstyled across browsers; the track/thumb must be
   restyled explicitly, and the filled portion left of the thumb can only
   be colored via an inline gradient background bound in the template. */
.budget-slider {
  width: 100%;
  height: 6px;
  border-radius: 3px;
  appearance: none;
  outline: none;
  cursor: pointer;
}

.budget-slider::-webkit-slider-thumb {
  appearance: none;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #2563eb;
  border: 2px solid white;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.25);
  cursor: pointer;
}

.budget-slider::-moz-range-thumb {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #2563eb;
  border: 2px solid white;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.25);
  cursor: pointer;
}

.budget-slider:focus-visible {
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.3);
}

.slider-bounds {
  display: flex;
  justify-content: space-between;
  font-size: 0.813rem;
  color: #64748b;
  margin-top: 0.5rem;
}

.place-order-btn {
  background: #2563eb;
  color: white;
  padding: 0.5rem 1rem;
  border: none;
  border-radius: 6px;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
}

.place-order-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.submit-success {
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  color: #166534;
  padding: 1rem;
  border-radius: 6px;
  margin-bottom: 1.5rem;
}

.empty-state {
  text-align: center;
  padding: 2rem;
  color: #64748b;
  font-size: 0.875rem;
}

.restock-table {
  table-layout: fixed;
  width: 100%;
}

.col-sku {
  width: 100px;
}

.col-name {
  width: 220px;
}

.col-demand {
  width: 130px;
}

.col-qty {
  width: 120px;
}

.col-cost {
  width: 120px;
}

.col-lead {
  width: 100px;
}
</style>
